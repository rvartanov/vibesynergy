"""The fallback model (#1062): one general setting that takes over when the provider of a task
gives an error, in the chat, in a run and in a single call; what it is told, what it costs, and
where it says that it happened. Every model, key and answer here is made up."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat import FakeModel, StreamingModel, enable, events_of, said, tool_use
from test_coach_runner import DAY, morning_write

from vibesynergy import ai_view
from vibesynergy.coach_runner import catalog, chat, fallback, one_call, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import LIMIT_CODES, ModelError, ResponsesClient, refusal
from vibesynergy.core.timeutil import user_today
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import inbox
from vibesynergy.store.schema import coach_run

MAIN = {"provider": "anthropic", "model": "claude-opus-5-6", "reasoning": "high"}
OTHER = {"provider": "openai", "model": "gpt-6.2-sol", "reasoning": ""}
BUSY = "rate limited by the API (429)"


def down(text: str = "API error 500", **more) -> ModelError:
    return ModelError(text, retry=True, **more)


@pytest.fixture
def rt(runtime, monkeypatch):
    enable(runtime, tasks={"chat": MAIN, "plan_chat": MAIN})
    runner_settings.set_api_key(runtime, "sk-made-up-other", provider="openai")
    runner_settings.save(runtime, {"fallback": OTHER})
    monkeypatch.setattr(fallback, "WAIT_S", 0)
    return runtime


@pytest.fixture
def models(monkeypatch):
    """The clients per provider, with the answers a test gives them."""
    found: dict[str, FakeModel] = {}

    def client(rt, given, provider):
        if given is not None:
            return given
        made = found[provider]
        if isinstance(made, Exception):
            raise made
        return made

    monkeypatch.setattr(runner, "_provider_client", client)
    return found


def ask(rt, text="Hoe pak ik de duurloop aan?"):
    _user, answer = chat.send(rt, text, None, background=False)
    return chat_q.get_message(rt.engine, answer["id"])


def last_run(rt) -> dict:
    with rt.engine.connect() as conn:
        return dict(
            conn.execute(select(coach_run).order_by(coach_run.c.id.desc())).mappings().first()
        )


def test_the_chat_goes_on_and_says_so(rt, models) -> None:
    models["anthropic"] = FakeModel(down(BUSY), down(BUSY))
    models["openai"] = FakeModel(said("Rustig aan."))
    answer = ask(rt)
    assert (answer["status"], answer["text"]) == ("done", "Rustig aan.")
    [item] = [t for t in answer["tools"] if t.get("fallback")]
    over = item["fallback"]
    assert over["from"] == {"provider": "anthropic", "model": MAIN["model"]}
    # Without a level of its own it takes the task's.
    assert over["to"] == {"provider": "openai", "model": "gpt-6.2-sol", "reasoning": "high"}
    assert over["why"] == "busy" and over["retried"] and over["paid"]
    sent = models["openai"].requests[0]
    assert sent["model"] == "gpt-6.2-sol" and sent["reasoning_effort"] == "high"
    assert not {"thinking", "output_config", "cache_control"} & set(sent)
    run = last_run(rt)
    assert run["model"] == "gpt-6.2-sol" and run["harness"]["fallback"] == over
    assert [s["model"] for s in run["harness"]["segments"]] == [MAIN["model"], "gpt-6.2-sol"]
    assert run["cost_usd"] == pytest.approx((1000 * 2 + 200 * 10) / 1e6)
    # The next message starts on the chosen model again.
    models["anthropic"].script.append(said("Weer terug."))
    assert ask(rt)["text"] == "Weer terug."


def test_a_turn_that_fails_halfway_is_not_done_twice(rt, models, monkeypatch) -> None:
    first = tool_use("vibesynergy_today", {}, text="Even kijken.")
    first["content"].insert(0, {"type": "thinking", "thinking": "hm", "signature": "s"})
    second = tool_use("vibesynergy_week", {}, n=2)
    models["anthropic"] = FakeModel(first, down("API error 500 (server_error)"))
    models["openai"] = FakeModel(second, said("Zo doen we het."))
    answer = ask(rt)
    assert answer["text"] == "Even kijken.\n\nZo doen we het."
    assert [t["tool"] for t in answer["tools"]] == [
        "vibesynergy_today",
        fallback.TOOL,
        "vibesynergy_week",
    ]
    told, own = models["openai"].requests
    # What the first model did is told in words, without its signed thinking and tool calls.
    kinds = [
        b["type"] for m in told["messages"] if isinstance(m["content"], list) for b in m["content"]
    ]
    assert set(kinds) == {"text"}
    assert "Already done in this turn: vibesynergy_today" in json.dumps(told["messages"])
    # The fallback's own calls stay calls.
    kinds = [
        b["type"] for m in own["messages"] if isinstance(m["content"], list) for b in m["content"]
    ]
    assert kinds.count("tool_use") == kinds.count("tool_result") == 1


def test_half_an_answer_is_not_kept(rt, models, monkeypatch) -> None:
    events = events_of(monkeypatch)

    class Breaks(FakeModel):
        def stream(self, request, on_text, stop=None):
            on_text("Half een")
            raise down("the answer broke off before it was complete")

    models["anthropic"], models["openai"] = Breaks(), StreamingModel(said("Heel antwoord."))
    assert ask(rt)["text"] == "Heel antwoord."
    streamed = "".join(d["text"] for e, d in events if e == "delta")
    assert streamed == "Half een\n\nHeel antwoord."


def test_what_the_failed_call_cost_counts(rt, models) -> None:
    models["anthropic"] = FakeModel(down(usage={"input_tokens": 1000, "output_tokens": 100}))
    models["openai"] = FakeModel(said())
    ask(rt)
    costs = ((1000 * 4 + 100 * 20) / 1e6, (1000 * 2 + 200 * 10) / 1e6)
    both = last_run(rt)
    assert both["cost_usd"] == pytest.approx(sum(costs))
    assert (both["input_tokens"], both["output_tokens"]) == (2000, 300)
    # Each under its own model, in a chat turn and in a single call.
    models["anthropic"] = FakeModel(down(usage={"input_tokens": 1000, "output_tokens": 100}))
    models["openai"] = FakeModel(said("goed"))
    one_call.ask(ai_view.runtime(rt), "diary", "Say it.", "Wat?", str, max_tokens=500)
    for run in (both, last_run(rt)):
        assert run["cost_usd"] == pytest.approx(sum(costs))
        parts = run["harness"]["segments"]
        assert [p["model"] for p in parts] == [MAIN["model"], "gpt-6.2-sol"]
        assert [p["output_tokens"] for p in parts] == [100, 200]
        assert [p["cost_usd"] for p in parts] == pytest.approx(costs)


def test_when_the_fallback_fails_too_both_are_said(rt, models) -> None:
    models["anthropic"], models["openai"] = (
        FakeModel(down(BUSY), down(BUSY)),
        FakeModel(down("API error 503")),
    )
    assert ask(rt)["status"] == "failed"
    error = last_run(rt)["error"]
    assert BUSY in error and "the fallback model: API error 503" in error


def test_no_fallback_where_the_provider_is_not_at_fault(rt, models) -> None:
    models["openai"] = FakeModel()
    # The monthly budget is spent, with what the failed call cost.
    runner_settings.save(rt, {"monthly_cap_usd": 1})
    models["anthropic"] = FakeModel(down(usage={"input_tokens": 0, "output_tokens": 60_000}))
    assert ask(rt)["status"] == "failed"
    runner_settings.save(rt, {"monthly_cap_usd": 90})
    # The same model again would give the same error.
    runner_settings.save(rt, {"fallback": MAIN})
    models["anthropic"] = FakeModel(down())
    assert ask(rt)["status"] == "failed"
    # Switched off.
    runner_settings.save(rt, {"fallback": {}})
    models["anthropic"] = FakeModel(down())
    assert ask(rt)["status"] == "failed"
    assert models["openai"].requests == []


def test_a_provider_that_is_signed_out_falls_back_too(rt, models) -> None:
    runner_settings.clear_api_key(rt)
    models["anthropic"] = runner.RunnerError("no anthropic API key", retry=False)
    models["openai"] = FakeModel(said("Ik ben er."))
    answer = ask(rt)
    assert answer["text"] == "Ik ben er."
    assert answer["tools"][0]["fallback"]["why"] == "access"


def test_a_single_call_and_the_notice(rt, models) -> None:
    models["anthropic"] = FakeModel(
        down("could not reach the API"), down("could not reach the API")
    )
    models["openai"] = FakeModel(said("goed"), said("goed"))
    view = ai_view.runtime(rt)
    for _ in range(2):
        state, found = one_call.ask(view, "diary", "Say it.", "Wat?", str, max_tokens=500)
        assert (state, found) == ("ok", "goed")
    today = user_today(rt.settings.timezone)
    twice = inbox.inbox(rt, today)["notices"]
    assert not [n for n in twice if n["kind"] == "model_fallback"]  # now and then: no notice
    models["anthropic"] = FakeModel(down("could not reach the API"))
    models["openai"] = FakeModel(said("goed"))
    assert one_call.ask(view, "diary", "Say it.", "Wat?", str, max_tokens=500)[1] == "goed"
    sent = models["openai"].requests[0]
    assert sent["max_tokens"] == 500 and "reasoning_effort" not in sent
    run = last_run(rt)
    assert run["harness"]["fallback"]["why"] == "unreachable"
    assert run["harness"]["segments"][0]["model"] == "gpt-6.2-sol"
    notices = inbox.inbox(rt, today)["notices"]
    [line] = [n for n in notices if n["kind"] == "model_fallback"]
    assert line["count"] == 3 and line["to"]["model"] == "gpt-6.2-sol"


def test_a_scheduled_run_finishes_on_the_fallback(rt, models) -> None:
    runner_settings.save(rt, {"tasks": {"morning": MAIN}})
    look = tool_use("vibesynergy_thresholds", {}, n=1)
    models["anthropic"] = FakeModel(look, down("API error 500 (server_error)"))
    write = tool_use("vibesynergy_coach_write", morning_write(), n=2)
    models["openai"] = FakeModel(write, said("Klaar."))
    result = runner.run(rt, "morning", DAY.isoformat(), DAY)
    assert (result.status, result.turns) == ("done", 3)
    run = runner.get_run(rt, "morning", DAY.isoformat())
    assert run["model"] == "gpt-6.2-sol"
    harness = run["harness"]
    assert harness["fallback"]["why"] == "error"
    assert harness["cache"]["provider"] == "openai"
    first, second = harness["segments"]
    assert (first["model"], first["turns"]) == (MAIN["model"], 1)
    assert (second["model"], second["turns"]) == ("gpt-6.2-sol", 2)
    assert run["cost_usd"] == pytest.approx(first["cost_usd"] + second["cost_usd"])


def test_a_call_that_reads_a_picture(rt, models, monkeypatch) -> None:
    picture = {"type": "image", "source": {"type": "base64", "data": "cGljdHVyZQ=="}}
    content = [picture, {"type": "text", "text": "Lees dit."}]
    view = ai_view.runtime(rt)

    def read(sees):
        monkeypatch.setattr(catalog, "reads_images", lambda *a: sees)
        models["anthropic"] = FakeModel(down("bad request: cGljdHVyZQ=="))
        models["openai"] = FakeModel(said("gelezen"))
        return one_call.ask(view, "diary", "Read it.", content, str, max_tokens=500)

    # Unknown is tried, with the picture; what the provider said is not kept.
    assert read(None) == ("ok", "gelezen")
    assert picture in models["openai"].requests[0]["messages"][0]["content"]
    assert "cGljdHVyZQ" not in json.dumps(last_run(rt)["harness"])
    # A model that is known not to see it would only make something up.
    assert read(False)[0] != "ok"
    assert models["openai"].requests == []


def test_the_setting_is_checked_and_can_go(rt) -> None:
    with TestClient(create_portal_app(rt), base_url="http://127.0.0.1") as portal:
        write = {"x-vibesynergy": "portal", "origin": "http://127.0.0.1"}

        def post(value):
            return portal.post(
                "/api/coach-runner/settings", json={"fallback": value}, headers=write
            )

        assert portal.get("/api/coach-runner").json()["data"]["fallback"] == OTHER
        assert post({**OTHER, "provider": "nobody"}).status_code == 400
        assert post({**OTHER, "other": "x"}).status_code == 400
        assert runner_settings.load(rt).fallback == OTHER
        assert post({}).json()["data"]["fallback"] == {}


def test_why_in_plain_kinds() -> None:
    for text, kind in (
        (BUSY, "busy"),
        ("the API key was refused (401)", "access"),
        ("could not reach the API", "unreachable"),
        ("the answer broke off before it was complete", "unreachable"),
        ("API error 500", "error"),
    ):
        assert fallback.why(text) == kind


def refused(code: str, status: int = 429, **more) -> ModelError:
    body = {"error": {"code": code, "message": "secret words", **more}}
    return ResponsesClient._error(status, body, {"retry-after": "0"})


def test_a_provider_that_is_busy_for_a_moment_is_asked_once_more(rt, models) -> None:
    models["anthropic"] = FakeModel(refused("rate_limit_exceeded"), said("Rustig aan."))
    answer = ask(rt)
    assert answer["text"] == "Rustig aan."
    assert not [t for t in answer["tools"] if t.get("fallback")]


@pytest.mark.parametrize(
    "error",
    [
        refused("subscription_sharing_usage_limit_exceeded"),
        # In the middle of a stream there is no status.
        refused("subscription_sharing_usage_limit_exceeded", 0),
        refused("", type="usage_limit_reached", resets_in_seconds=3600),
    ],
)
def test_a_used_up_limit_goes_to_the_fallback_at_once_with_its_code(
    rt, models, error, monkeypatch
) -> None:
    models["anthropic"], models["openai"] = FakeModel(error), FakeModel(said("Rustig aan."))
    [item] = [t for t in ask(rt)["tools"] if t.get("fallback")]
    over = item["fallback"]
    assert over["why"] == "limit" and over["code"] in LIMIT_CODES and "retried" not in over
    assert ("resets_at" in over) == (over["code"] == "usage_limit_reached")
    assert "secret words" not in json.dumps(last_run(rt)["harness"])
    monkeypatch.setattr(inbox, "KEEPS_FAILING", 1)
    [notice] = [n for n in inbox._fallbacks(rt.engine)]
    assert notice["code"] == over["code"] and notice["paid"]


def test_a_long_wait_or_half_an_answer_is_not_tried_again(rt, models) -> None:
    long = ModelError(BUSY, retry=True, refused={"status": 429, "wait_s": 60.0})
    billed = ModelError(BUSY, retry=True, usage={"input_tokens": 10})
    for error in (long, billed):
        models["anthropic"], models["openai"] = FakeModel(error), FakeModel(said("Goed."))
        assert ask(rt)["text"] == "Goed."


def test_what_a_provider_says_is_kept_without_its_words() -> None:
    assert refusal(429, "<html>", None) == {"status": 429}
    assert refusal(0, {"error": {"code": "a b <script>"}}) == {}
    assert refusal(429, {"error": {"resets_at": 1}}, {"retry-after": "soon"}) == {"status": 429}
    assert refusal(429, {"error": {"type": "rate_limit_error"}}, {"retry-after": "7"}) == {
        "status": 429,
        "code": "rate_limit_error",
        "wait_s": 7.0,
    }
