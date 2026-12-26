"""The drawings of exercises under an answer in the chat (#1046): the AI coach names them, the
app draws them from the exercise library. The model is a scripted fake."""

from __future__ import annotations

import json

import pytest
from test_chat import FakeModel, enable, said, tool_use
from test_chat_functions import rt  # noqa: F401

from vibesynergy.coach_runner import chat, chat_exercises
from vibesynergy.query import chat as chat_q


def _ask(rt, args: dict) -> tuple[FakeModel, dict]:  # noqa: F811
    enable(rt)
    fake = FakeModel(tool_use(chat_exercises.TOOL, args), said("Rustig aan."))
    chat.send(rt, "Leg de oefeningen uit", client=fake, background=False)
    answer = chat_q.last_answer(rt.engine, chat_q.main_session(rt.engine)["id"], 10**9)
    return fake, next(i for i in answer["tools"] if i["tool"] == chat_exercises.TOOL)


def test_names_and_ids_become_exercises_of_the_library(rt):  # noqa: F811
    names = ["Heupbrug", "clamshell", "glute_bridge", "Made-up exercise"]
    fake, item = _ask(rt, {"exercises": names})
    assert item["ok"] and "write" not in item
    assert item["result"] == {"kind": "exercises", "ids": ["glute_bridge", "clamshell"]}
    told = json.dumps(fake.requests[1]["messages"], ensure_ascii=False)
    assert "not_in_library" in told and "single_leg_glute_bridge" in told  # it can choose again


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"exercises": []},
        {"exercises": "plank"},
        {"exercises": ["Made-up exercise"]},
        {"exercises": ["plank"] * (chat_exercises.MAX_EXERCISES + 1)},
    ],
)
def test_nothing_to_show_is_an_error_for_the_coach(rt, args):  # noqa: F811
    _, item = _ask(rt, args)
    assert not item["ok"] and "result" not in item
