"""Another OpenAI-compatible API as a provider: its address, key, list, levels and cost."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from vibesynergy import ai_view
from vibesynergy.coach_runner import catalog, pricing, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelError, OpenAICompatClient, request_options

KEY = "made-up-gateway-key"
FETCH = catalog.fetch_models


@pytest.fixture
def service(monkeypatch):
    """A made-up gateway; ``seen`` holds (path, key, body)."""
    monkeypatch.setattr(catalog, "fetch_models", FETCH)  # it is this machine, no provider
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, body, kind="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization"), None))
            rows = [{"id": "maker/claude-opus-9-test"}, {"id": "plain-model"}, {"id": "embed-1"}]
            self._answer(json.dumps({"data": rows}).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("Authorization"), body))
            part = {"choices": [{"delta": {"content": "Ready."}, "finish_reason": "stop"}]}
            usage = {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}
            lines = [f"data: {json.dumps(x)}\n\n" for x in (part, usage)] + ["data: [DONE]\n\n"]
            self._answer("".join(lines).encode(), "text/event-stream")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", seen
    server.shutdown()
    server.server_close()


def test_a_gateway_works_with_only_its_address(runtime, service):
    url, seen = service
    cfg = runner_settings.save(runtime, {"compatible_url": url + "/chat/completions"})
    assert cfg.compatible_url == url and cfg.usable("compatible") and cfg.api_key_set
    found = catalog.refresh(runtime, "compatible")
    assert [m["id"] for m in found["models"]] == ["maker/claude-opus-9-test", "plain-model"]
    levels = [m["reasoning"]["values"] for m in found["models"]]
    assert levels == [list(catalog.EFFORT_LEVELS), []]
    assert catalog.reads_images(runtime, "compatible", "maker/claude-opus-9-test") is True
    assert catalog.reads_images(runtime, "compatible", "plain-model") is None

    runner_settings.set_api_key(runtime, KEY, provider="compatible")
    client = runner._client(ai_view.runtime(runtime), None, "compatible")
    options = request_options("compatible", "maker/claude-opus-9-test", "high")
    assert options == {"reasoning_effort": "high"}
    messages = [{"role": "user", "content": "Hi"}]
    answer = client.create({"model": "plain-model", "messages": messages, **options})
    assert answer["content"] == [{"type": "text", "text": "Ready."}]
    assert [(path, key) for path, key, _ in seen] == [
        ("/v1/models", None),
        ("/v1/chat/completions", f"Bearer {KEY}"),
    ]
    assert seen[-1][2]["reasoning_effort"] == "high"
    # No price is made up; what the service reports counts.
    counts = pricing.tokens(answer["usage"])
    assert counts["input"] == 7
    assert runner.run_cost("compatible", client, counts, "plain-model") == 0
    told = pricing.tokens({**answer["usage"], "cost_usd": 0.02})
    assert runner.run_cost("compatible", client, told, "plain-model") == pytest.approx(0.02)


def test_a_key_and_list_belong_to_their_server(runtime, service):
    url, _ = service
    runner_settings.save(runtime, {"compatible_url": url})
    runner_settings.set_api_key(runtime, KEY, provider="compatible")
    catalog.refresh(runtime, "compatible")
    runner_settings.save(runtime, {"compatible_url": url})
    assert catalog.view(runtime, "compatible")["source"] == "provider"
    runner_settings.save(runtime, {"compatible_url": url + "/other"})
    assert runner_settings.api_key(runtime, "compatible") == KEY
    assert catalog.view(runtime, "compatible")["source"] == "none"
    cfg = runner_settings.save(runtime, {"compatible_url": "https://other.example.test/v1/"})
    assert cfg.compatible_url == "https://other.example.test/v1"
    assert runner_settings.api_key(runtime, "compatible") is None
    for bad in ("api.example.test", "https://", "https://a.example.test/v1 x"):
        with pytest.raises(runner_settings.RunnerSettingsError):
            runner_settings.save(runtime, {"compatible_url": bad})
    assert not runner_settings.save(runtime, {"compatible_url": ""}).usable("compatible")
    with pytest.raises(runner.RunnerError):
        runner._client(ai_view.runtime(runtime), None, "compatible")


def test_a_level_in_the_name_is_not_sent_as_well(runtime, monkeypatch):
    """A gateway lists a model once more per thinking level; a level beside it is refused."""
    base, fixed = "sub-x/claude-opus-9-test", "sub-x/claude-opus-9-test/medium"
    unknown = "local-x/made-up-7b"
    rows = [
        {"id": x, "name": "", "created": "", "reasoning": {"kind": "effort", "values": ["high"]}}
        for x in (
            base,
            fixed,
            f"{base}/max",
            "other/low",
            unknown,
            f"{unknown}/none",
            f"{unknown}/low",
            f"{unknown}/minimal",
        )  # as a list fetched before had them
    ]
    monkeypatch.setattr(catalog, "fetch_models", lambda *a: rows)
    runner_settings.save(runtime, {"compatible_url": "https://gateway.example.test/v1"})
    catalog.refresh(runtime, "compatible")

    # The plain name takes the levels it is listed with, also for a maker nobody knows here.
    assert catalog.reasoning(runtime, "compatible", base)["values"] == ["medium", "max"]
    spec = catalog.reasoning(runtime, "compatible", unknown)
    assert spec == {"kind": "effort", "values": ["off", "low"]}
    assert request_options("compatible", unknown, "off", spec) == {"reasoning_effort": "none"}
    for name in (fixed, f"{base}/max", "elsewhere/gpt-6-sol/low"):
        spec = catalog.reasoning(runtime, "compatible", name)
        assert spec["kind"] == "none"
        level = catalog.resolve(spec, "high")
        assert request_options("compatible", name, level, spec) == {}
        assert request_options("compatible", name, "high") == {}
    assert catalog.reads_images(runtime, "compatible", fixed) is True

    seen = catalog.view(runtime, "compatible")
    assert {m["id"]: m.get("level") for m in seen["models"]} == {
        base: None,
        fixed: "medium",
        f"{base}/max": "max",
        "other/low": None,  # no such model without the level: an ordinary name
        unknown: None,
        f"{unknown}/none": "off",
        f"{unknown}/low": "low",
        f"{unknown}/minimal": None,  # the picker has no such level: only the name offers it
    }
    assert seen["suggested"]["heavy"] == base
    # Another provider's names are its own.
    assert catalog.hinted("openai", "gpt-6-sol")["kind"] == "effort"

    # A name with its level can be chosen and stays; the level of the task does not come along.
    tasks = {"chat": {"provider": "compatible", "model": base, "reasoning": "max"}}
    runner_settings.save(runtime, {"tasks": tasks})
    tasks = {"chat": {"provider": "compatible", "model": fixed, "reasoning": "max"}}
    cfg = runner_settings.save(runtime, {"tasks": tasks})
    assert (cfg.tasks["chat"]["model"], cfg.tasks["chat"]["reasoning"]) == (fixed, "")


class _Answer:
    def __init__(self, status, headers, lines=(), body=None):
        self.status_code, self.headers, self._lines, self._body = status, headers, lines, body
        self.text = json.dumps(body or {})

    def json(self):
        return self._body

    def close(self):
        pass

    def iter_content(self, chunk_size=None):
        return iter(line + b"\n\n" for line in self._lines)


@pytest.mark.parametrize("again", [True, False])
def test_an_answer_that_breaks_off_is_an_error(again):
    """After the first part an error comes as a part of the stream: no answer, and not asked
    again where the service says so."""
    headers = {} if again else {"x-should-retry": "false"}
    parts = [
        {"choices": [{"delta": {"content": "Half"}}]},
        {"error": {"message": "It ended early.", "code": "incomplete"}},
    ]
    lines = [f"data: {json.dumps(part)}".encode() for part in parts]
    stream = _Answer(200, {**headers, "content-type": "text/event-stream"}, lines)
    refused = _Answer(502, headers, body={"error": {"code": "outcome_unknown"}})
    for answer in (stream, refused):
        client = OpenAICompatClient(
            "https://gateway.example.test/v1",
            KEY,
            provider="compatible",
            streaming=True,
            http=lambda *a, _answer=answer, **k: _answer,
        )
        with pytest.raises(ModelError) as failed:
            client.create({"model": "m", "messages": [{"role": "user", "content": "Hi"}]})
        assert failed.value.retry is again
        assert failed.value.refused["code"] in ("incomplete", "outcome_unknown")
        if answer is stream or not again:
            assert failed.value.cost_unknown and failed.value.usage
