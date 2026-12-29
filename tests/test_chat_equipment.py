"""The small form "What you can use" in the chat (#256): the AI coach fills it in, the athlete
saves it. Synthetic data; the model is a scripted fake."""

from __future__ import annotations

from datetime import timedelta

import pytest
from test_chat import DAY, FakeModel, enable, last_answer, said, tool_use
from test_chat_functions import freeze, portal, rt  # noqa: F401

from vibesynergy.coach_runner import chat
from vibesynergy.query import equipment_plan, plan_builder

TOOL = "chat_equipment_form"
WEEK = {
    "items": ["pool"],
    "from": (DAY + timedelta(days=7)).isoformat(),
    "to": (DAY + timedelta(days=13)).isoformat(),
}


def _ask(rt, ask: dict, *more: dict) -> tuple[FakeModel, dict]:  # noqa: F811
    enable(rt)
    fake = FakeModel(tool_use(TOOL, ask), said("Dan vervalt je zwemtraining."), *more)
    chat.send(rt, "Volgende week geen zwembad", client=fake, background=False)
    answer = last_answer(rt)
    return fake, next(i for i in answer["tools"] if i["tool"] == TOOL)


def test_the_form_is_always_offered_and_writes_nothing(rt):  # noqa: F811
    fake, item = _ask(rt, WEEK)
    assert TOOL in [d["name"] for d in fake.requests[0]["tools"]]
    assert item["ok"] and "write" not in item
    assert item["result"] == {"kind": "equipment", "change": WEEK}
    assert not plan_builder.chosen_settings(rt.settings.data_dir).get("equipment")


def test_what_does_not_fit_shows_no_form(rt):  # noqa: F811
    _, item = _ask(rt, {"items": ["rocket"]})
    assert item["ok"] is False and "result" not in item


@pytest.mark.parametrize("saved", [False, True])
def test_the_next_turn_knows_whether_it_was_saved(rt, saved):  # noqa: F811
    _ask(rt, WEEK)
    if saved:
        choice = equipment_plan.with_change({}, WEEK)
        equipment_plan.save(rt, choice["off"], choice["away"], DAY)
    fake = FakeModel(said("Goed."))
    chat.send(rt, "Liever een extra fietsrit", client=fake, background=False)
    said_before = str(fake.requests[0]["messages"])
    assert ("(opgeslagen)" in said_before) is saved
    assert ("(niet opgeslagen)" in said_before) is not saved


def test_what_is_stored_already_shows_no_form(rt):  # noqa: F811
    choice = equipment_plan.with_change({}, WEEK)
    equipment_plan.save(rt, choice["off"], choice["away"], DAY)
    _, item = _ask(rt, WEEK)
    assert item["ok"] and "result" not in item


def test_available_again_says_which_absence_ends(rt):  # noqa: F811
    now = {"item": "pool", "from": DAY.isoformat(), "to": (DAY + timedelta(days=3)).isoformat()}
    later = {"item": "pool", "from": WEEK["from"], "to": WEEK["to"]}
    equipment_plan.save(rt, [], [now, later], DAY)
    fake, item = _ask(rt, {"items": ["pool"], "available": True})
    assert item["result"]["change"]["ends"] == [now]
    assert '"ends"' in str(fake.requests[1]["messages"])
