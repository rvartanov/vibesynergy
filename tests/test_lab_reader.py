# ruff: noqa: F811
"""Lab results out of the picture of a report (#219): what goes to the model, what comes back
and what is kept of it. The model is a scripted fake; every value and picture is made up."""

from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat import WRITE, FakeModel, enable, rt, said  # noqa: F401

from vibesynergy.coach_runner import catalog, chat, lab_reader, one_call, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import (
    AnthropicClient,
    ModelError,
    OpenAICompatClient,
    ResponsesClient,
    estimate,
    with_usage,
)
from vibesynergy.portal.app import create_portal_app
from vibesynergy.store.schema import coach_run

JPEG = b"\xff\xd8\xff\xe0" + b"made-up picture" * 20
ENCODED = base64.b64encode(JPEG).decode()
ROW = {"name": "Ferritine", "value": "50", "unit": "µg/L", "range": "20 - 200"}
EMPTY = {"date": "", "sample": ""}


def page(*rows, day=None):
    return said(json.dumps({"date": day, "results": list(rows)}))


def runs(rt):
    with rt.engine.connect() as conn:
        return conn.execute(select(coach_run)).mappings().all()


def test_a_page_is_one_counted_call_with_only_the_picture(rt):
    enable(rt)
    model = FakeModel(page(ROW, day="01-02-2030"))
    got = lab_reader.read(rt, JPEG, client=model)
    assert got == {"state": "ok", "page": {"date": "01-02-2030", "results": [{**ROW, **EMPTY}]}}
    request = model.requests[0]
    assert "tools" not in request and len(request["messages"]) == 1
    image, text = request["messages"][0]["content"]
    assert image["source"] == {"type": "base64", "media_type": "image/jpeg", "data": ENCODED}
    # Nothing of the athlete goes along: the instruction is the same for everyone.
    assert request["system"] == [{"type": "text", "text": lab_reader.INSTRUCTION}]
    assert text == {"type": "text", "text": "Copy the results on this page."}
    (run,) = runs(rt)
    assert (run["status"], run["harness"]["task"]) == ("done", "lab_reader")
    assert run["cost_usd"] > 0


def test_two_pages_at_the_same_moment_are_both_read_and_counted(rt, monkeypatch):
    enable(rt)
    now = one_call.utc_now()
    monkeypatch.setattr(one_call, "utc_now", lambda: now)
    model = FakeModel(page(ROW), page(ROW))
    assert [lab_reader.read(rt, JPEG, client=model)["state"] for _ in range(2)] == ["ok", "ok"]
    assert len(runs(rt)) == 2


def test_numbers_stay_as_printed_and_unclear_stays_empty():
    answer = (
        '```json\n{"date": null, "results": [{"name": "A", "value": 5.10, "unit": null},'
        ' {"name": null, "value": "1,5"}, {"name": "B", "value": null}, {"unit": "g/L"}, 7]}\n```'
    )
    got = lab_reader.clean(answer)
    assert got is not None and got["date"] == ""
    assert [(r["name"], r["value"]) for r in got["results"]] == [
        ("A", "5.10"),
        ("", "1,5"),
        ("B", ""),
    ]
    for wrong in (
        "",
        "I see no report",
        '{"results": "none"}',
        '{"date": null, "results": [{"name": "A"',
    ):
        assert lab_reader.clean(wrong) is None


def test_a_page_without_results_is_read_not_failed(rt):
    enable(rt)
    got = lab_reader.read(rt, JPEG, client=FakeModel(page()))
    assert got == {"state": "ok", "page": {"date": "", "results": []}}


@pytest.mark.parametrize(
    "script",
    [ModelError(f"API error 400: bad image {ENCODED}", retry=False), said("no idea")],
    ids=["refused", "useless"],
)
def test_nothing_of_the_picture_is_kept_when_reading_fails(rt, caplog, script):
    enable(rt)
    caplog.set_level("DEBUG")
    got = lab_reader.read(rt, JPEG, client=FakeModel(script))
    assert got == {"state": "failed", "page": None}
    (run,) = runs(rt)
    assert run["status"] == "failed"
    assert run["error"] in ("API error 400", "no usable answer")
    kept = json.dumps(dict(run), default=str) + caplog.text
    assert ENCODED[:20] not in kept and "bad image" not in kept


def test_it_says_why_no_page_can_be_read(rt, monkeypatch):
    assert lab_reader.read(rt, JPEG) == {"state": "off", "page": None}
    enable(rt)
    assert lab_reader.state(rt) == "ok"
    monkeypatch.setattr(catalog, "reads_images", lambda *_: False)
    model = FakeModel()
    assert lab_reader.read(rt, JPEG, client=model) == {"state": "no_images", "page": None}
    assert model.requests == []
    monkeypatch.setattr(chat, "unavailable", lambda _rt: "budget")
    assert lab_reader.state(rt) == "budget"


def test_the_route_takes_one_small_jpeg_and_stores_nothing(rt, monkeypatch):
    client = TestClient(create_portal_app(rt), base_url="https://server.example.ts.net:8447")
    where = "/api/lab-results/reader"
    assert client.get(where).json()["data"] == {"state": "off"}
    enable(rt)
    fake = FakeModel(page(ROW))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    headers = {**WRITE, "content-type": "image/jpeg"}
    assert client.post(where, content=JPEG).status_code == 403
    assert client.post(where, content=b"%PDF-1.7", headers=headers).status_code == 400
    large = JPEG + b"x" * lab_reader.MAX_BYTES
    assert client.post(where, content=large, headers=headers).status_code == 400
    assert fake.requests == []
    data = client.post(where, content=JPEG, headers=headers).json()["data"]
    assert data["state"] == "ok" and data["page"]["results"][0]["value"] == "50"
    assert client.get("/api/lab-results").json()["data"]["results"] == []


def test_a_picture_goes_out_in_each_provider_format():
    request = {
        "model": "model-a",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/jpeg", "data": ENCODED},
                    },
                    {"type": "text", "text": "Copy"},
                ],
            }
        ],
    }
    url = f"data:image/jpeg;base64,{ENCODED}"
    assert OpenAICompatClient.to_openai(request)["messages"][0]["content"] == [
        {"type": "image_url", "image_url": {"url": url}},
        {"type": "text", "text": "Copy"},
    ]
    assert ResponsesClient.to_responses(request)["input"][0]["content"] == [
        {"type": "input_image", "image_url": url},
        {"type": "input_text", "text": "Copy"},
    ]


def test_an_unknown_cost_counts_a_picture_as_a_picture():
    """Not by the length of its encoded text: one lost call would fill the monthly limit."""
    data = "A" * 4_000_000
    source = {"type": "base64", "media_type": "image/jpeg", "data": data}
    for body in (
        {"messages": [{"content": [{"type": "image", "source": source}]}]},
        {"messages": [{"content": [{"image_url": {"url": f"data:image/jpeg;base64,{data}"}}]}]},
    ):
        assert 4_000 < estimate(body, 10)["input_tokens"] < 6_000
        assert with_usage({"content": []}, body)["usage"]["input_tokens"] < 10_000


def test_the_client_never_logs_whole_requests(monkeypatch):
    import logging

    logging.getLogger("anthropic").setLevel(logging.DEBUG)  # as ANTHROPIC_LOG=debug does
    AnthropicClient("made-up")
    assert logging.getLogger("anthropic").level == logging.INFO


def test_which_models_read_images(rt):
    known = {"image_input": {"supported": True}}
    assert catalog.anthropic_images(known) == {"images": True}
    assert catalog.anthropic_images({}) == catalog.anthropic_images(None) == {}
    runner_settings.store(rt).set(
        catalog.CACHE_DOC,
        {"openrouter": {"models": [{"id": "a/b", "images": False}, {"id": "a/c", "images": True}]}},
    )
    for provider, model, reads in [
        ("openrouter", "a/b", False),
        ("openrouter", "a/c", True),
        ("openrouter", "a/d", None),
        ("local", "model-a", None),
        ("anthropic", "claude-sonnet-5", True),
        ("openai", "gpt-5.1", True),
        ("openai", "gpt-4", False),
        ("openai", "gpt-4-1106-preview", False),
        ("openai", "gpt-4o-mini", True),
        ("openai", "o3-mini", False),
        ("google", "gemini-3-flash", True),
        ("xai", "grok-3-mini", False),
        ("xai", "grok-4", True),
    ]:
        assert catalog.reads_images(rt, provider, model) is reads, (provider, model)
