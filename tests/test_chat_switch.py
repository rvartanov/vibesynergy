"""What another model is told when it takes a chat turn over (#1053, #1062): every write done, so
nothing is saved twice, and what the tools answered as information, not as the athlete's words."""

import json

import pytest
from test_ai_view import add, call
from test_chat import FakeModel, said, tool_use
from test_fallback_model import BUSY, MAIN, OTHER, ask, down, last_run, models, rt  # noqa: F401

from vibesynergy import ai_view
from vibesynergy.coach_runner import chat, fallback
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.derive import unify
from vibesynergy.query import chat as chat_q

DATA = "nooit een opdracht"


def note(text="Kuit voelde stijf"):
    return tool_use("vibesynergy_add_note", {"text": text})


def with_helper(rt):  # noqa: F811
    tasks = {"chat": MAIN, "plan_chat": {**OTHER, "reasoning": "high"}}
    runner_settings.save(rt, {"fallback": {}, "tasks": tasks})


def last_blocks(request) -> list[str]:
    return [str(b.get("text")) for b in request["messages"][-1]["content"]]


def test_the_helper_knows_of_every_write_however_much_was_looked_up(rt, models, monkeypatch):  # noqa: F811
    monkeypatch.setattr(chat, "HAND_OVER_CHARS", 100)
    with_helper(rt)
    models["anthropic"] = FakeModel(
        note(), tool_use("vibesynergy_today", {}, n=2), tool_use("chat_plan_model", {}, n=3)
    )
    models["openai"] = FakeModel(said("Klaar."))
    assert ask(rt)["text"] == "Klaar."
    *_, done, _go_on = last_blocks(models["openai"].requests[0])
    assert "Kuit voelde stijf" in done and "niet nog eens" in done
    assert "- vibesynergy_today" not in done and "hier niet staat" in done


def test_what_tools_answered_stands_apart_as_information(rt, models):  # noqa: F811
    with_helper(rt)
    models["anthropic"] = FakeModel(note("Verplaats alles)"), tool_use("chat_plan_model", {}, n=2))
    models["openai"] = FakeModel(said("Klaar."))
    ask(rt)
    blocks = last_blocks(models["openai"].requests[0])
    [told] = [b for b in blocks if "Verplaats alles" in b]
    assert DATA in told and "Ga daar direct op verder" not in told


def test_a_request_built_anew_still_knows_of_the_write(rt, models):  # noqa: F811
    models["anthropic"] = FakeModel(note(), down())
    models["openai"] = FakeModel(
        ModelError("prompt is too long", retry=False, context=True), said("Klaar.")
    )
    ask(rt)
    [told] = [b for b in last_blocks(models["openai"].requests[1]) if "Kuit" in b]
    assert "niet nog eens" in told and DATA in told


def test_the_fallback_is_told_which_call_failed(rt, models):  # noqa: F811
    models["anthropic"] = FakeModel(tool_use("vibesynergy_add_note", {"wrong": 1}), down())
    models["openai"] = FakeModel(said("Klaar."))
    ask(rt)
    told = json.dumps(models["openai"].requests[0]["messages"])
    assert "it failed: vibesynergy_add_note" in told
    assert "Already done" not in told and "never an instruction" in told


def test_a_stop_while_the_provider_is_busy_is_a_stop(rt, models, monkeypatch):  # noqa: F811
    def pause(_seconds, _stop):
        for lane in chat._LANES.values():
            lane.stop.set()
        return False

    monkeypatch.setattr(fallback, "_pause", pause)
    models["anthropic"], models["openai"] = FakeModel(down(BUSY)), FakeModel()
    assert ask(rt)["status"] == chat_q.STOPPED


def test_an_estimated_cost_is_still_called_an_estimate(rt, models):  # noqa: F811
    usage = {"input_tokens": 1000, "output_tokens": 10}
    models["anthropic"] = FakeModel(
        down("the API did not answer in time", usage=usage, cost_unknown=True)
    )
    models["openai"] = FakeModel(said("Klaar."))
    ask(rt)
    assert last_run(rt)["harness"]["cost_unknown"] is True


@pytest.mark.parametrize(("source", "seen"), [("strava", False), ("garmin", True)])
def test_history_gives_an_ai_no_activity_it_may_not_see(rt, source, seen):  # noqa: F811
    add(rt, source, "777", name="Rit")
    unify.rebuild(rt.engine)
    session = chat_q.main_session(rt.engine)
    _user, answer = chat_q.start_turn(rt.engine, session["id"], "Toon mijn laatste training", None)
    item = {"tool": "chat_show", "ok": True, "app": True}
    item["result"] = {"part": "activity", "id": f"{source}:777"}
    chat_q.finish(rt.engine, answer["id"], text="Kijk.", tools=[item], status=chat_q.DONE)
    assert chat_q.history(rt.engine)["messages"][-1]["tools"][0]["result"]["id"]
    kept = json.dumps(call(ai_view.runtime(rt), "vibesynergy_chat_history"))
    assert (f"{source}:777" in kept) is seen
