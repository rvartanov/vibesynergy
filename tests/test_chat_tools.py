"""The chat's fixed core of tools and the lookup of the others (#913). The model is a scripted
fake; all data is synthetic."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_chat import enable, rt, said, send  # noqa: F401
from test_coach_runner import FakeModel, tool_use

from vibesynergy.coach_runner import chat, chat_tools, functions
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox

PROMPTS = Path(__file__).resolve().parents[1] / "docs" / "coach-prompts"
MAX_CORE_CHARS = 50_000  # the tools of an ordinary message; it was 124,000 before #913


def box(rt, fn=None) -> ToolBox:  # noqa: F811
    scopes = COACH_SCOPES | set(chat.registry.BY_ID["chat"].scopes)
    return ToolBox(rt, scopes, only=chat.function_tools(fn))


def look_up(*names: str, n: int = 1):
    return tool_use(chat_tools.FIND_TOOL, {"names": list(names)}, n)


def run_it(name: str, arguments, n: int = 2):
    return tool_use(chat_tools.CALL_TOOL, {"name": name, "arguments": arguments}, n)


def results(model: FakeModel, request: int) -> list[str]:
    content = model.requests[request]["messages"][-1]["content"]
    return [b["content"] for b in content if b.get("type") == "tool_result"]


def test_the_fixed_set_stays_small_and_hides_no_tool(rt):  # noqa: F811
    enable(rt)
    model = FakeModel(said("Hoi."))
    send(rt, model, "Hoi")
    tools = model.requests[0]["tools"]
    size = len(json.dumps(tools, ensure_ascii=False, separators=(",", ":")))
    assert size < MAX_CORE_CHARS, size
    names = {t["name"] for t in tools if t["name"].startswith("vibesynergy_")}
    assert names == chat_tools.CORE
    listed = next(t for t in tools if t["name"] == chat_tools.FIND_TOOL)["description"]
    rest = {f"vibesynergy_{n}" for n in re.findall(r"^- ([a-z_]+): \S", listed, re.M)}
    assert names | rest == chat.CHAT_TOOLS and not names & rest
    assert {f"vibesynergy_{n}" for n in chat_tools.LINES} <= rest  # no line for a tool that went


@pytest.mark.parametrize("fn", [None, *functions.FUNCTIONS.values()], ids=lambda f: f and f.id)
def test_every_tool_a_chat_prompt_names_is_shown(fn):
    allowed = chat.function_tools(fn)
    files = ["chat", *([fn.prompt] if fn else [])]
    text = "\n".join((PROMPTS / f"{name}.md").read_text(encoding="utf-8") for name in files)
    named = set(re.findall(r"vibesynergy_[a-z_]+[a-z]", text)) & allowed
    shown = chat_tools.shown(fn, allowed)
    assert named <= shown, sorted(named - shown)
    assert shown <= allowed


def test_a_tool_that_is_not_shown_is_found_and_run_in_the_same_turn(rt):  # noqa: F811
    enable(rt)
    model = FakeModel(look_up("gear"), run_it("gear", {}), said("Je hebt nog geen materiaal."))
    _, answer = send(rt, model, "Welke schoenen heb ik?")
    (found,) = results(model, 1)
    (tool,) = json.loads(found)["tools"]
    assert tool["name"] == "vibesynergy_gear" and "properties" in tool["parameters"]
    assert "data" in json.loads(results(model, 2)[0])
    # It counts as the tool itself, and the start of the request stayed the same.
    assert [t["tool"] for t in answer["tools"]] == [chat_tools.FIND_TOOL, "vibesynergy_gear"]
    assert all(t["ok"] for t in answer["tools"]) and answer["status"] == "done"
    assert model.requests[0]["tools"] == model.requests[1]["tools"] == model.requests[2]["tools"]
    assert model.requests[0]["system"] == model.requests[2]["system"]


def test_a_looked_up_write_is_a_write_with_its_undo(rt):  # noqa: F811
    enable(rt)
    race = {
        "name": "Example run",
        "date": "2030-05-04",
        "sport": "run",
        "priority": "B",
        "requested_by_athlete": True,
        "request_ref": "zet erin",
        "reason": "asked",
    }
    model = FakeModel(run_it("race_add", race), said("Staat erin."))
    _, answer = send(rt, model, "Zet de Example run erin")
    (item,) = answer["tools"]
    assert item["tool"] == "vibesynergy_race_add" and item["ok"], results(model, 1)
    assert item["write"] is True and item["undo"]["link"] == "#/planning/events"


def test_a_wrong_call_gets_the_parameters_with_the_refusal(rt):  # noqa: F811
    enable(rt)
    model = FakeModel(run_it("correlate", {"a": 1}), said("Dat lukte niet."))
    _, answer = send(rt, model, "Hangt slaap samen met hartslag?")
    assert answer["tools"][0]["ok"] is False
    (text,) = results(model, 1)
    assert '"name":"vibesynergy_correlate"' in text and '"parameters"' in text


@pytest.mark.parametrize("name", ["race_delete", "vibesynergy_sql", "chat_tool_call"])
def test_the_lookup_opens_no_other_tool(rt, name):  # noqa: F811
    enable(rt)
    model = FakeModel(look_up(name), run_it(name, {}), said("Dat kan ik niet."))
    _, answer = send(rt, model, "Doe iets anders")
    assert [t["ok"] for t in answer["tools"]] == [False, False]
    assert "Unknown tool" in results(model, 2)[0]


def test_a_lookup_takes_names_as_a_model_may_write_them(rt):  # noqa: F811
    every = box(rt).definitions()
    text, wrong = chat_tools.find("vibesynergy_gear", every)
    assert not wrong and json.loads(text)["tools"][0]["name"] == "vibesynergy_gear"
    many = ["gear", "stats", "trend", "body", "bests", "volume", "nothing"]
    found = json.loads(chat_tools.find(many, every)[0])
    assert len(found["tools"]) == chat_tools.MAX_FIND
    assert found["ask_again_for"] == ["vibesynergy_volume"]
    assert found["unknown"] == ["vibesynergy_nothing"]
    assert chat_tools.find([], every)[1] and chat_tools.find(None, every)[1]


def test_unwrap_reads_arguments_sent_as_text():
    call = chat_tools.CALL_TOOL
    assert chat_tools.unwrap(call, {"name": "gear", "arguments": '{"a": 1}'}) == (
        "vibesynergy_gear",
        {"a": 1},
    )
    assert chat_tools.unwrap(call, {"name": "gear"}) == ("vibesynergy_gear", {})
    assert chat_tools.unwrap(call, {"name": "gear", "arguments": "{"})[1] == "{"
    assert chat_tools.unwrap("vibesynergy_day", {"day": "x"}) == ("vibesynergy_day", {"day": "x"})
