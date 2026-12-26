"""What the AI coach can show of the app under an answer (#1049): fixed days, the pages of the
menu, and a plain error for what does not exist. The model is a scripted fake."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_chat import DAY, FakeModel, enable, last_answer, said, tool_use
from test_chat_functions import rt  # noqa: F401

from vibesynergy.coach_runner import chat, chat_show
from vibesynergy.query import thresholds

ROOT = Path(chat_show.__file__).parents[3]


def _ask(rt, args: dict) -> dict:  # noqa: F811
    enable(rt)
    fake = FakeModel(tool_use(chat_show.TOOL, args), said("Kijk maar."))
    chat.send(rt, "Laat zien", client=fake, background=False)
    return next(i for i in last_answer(rt)["tools"] if i["tool"] == chat_show.TOOL)


@pytest.mark.parametrize(
    ("args", "shown"),
    [
        ({"part": "week"}, {"part": "week", "date": str(DAY)}),
        ({"part": "month", "date": "2030-02-10"}, {"part": "month", "date": "2030-02-10"}),
        (
            {"part": "activities", "date": "2030-02-10", "end": "2030-02-16"},
            {"part": "activities", "date": "2030-02-10", "end": "2030-02-16"},
        ),
        ({"part": "night", "date": "2030-02-10"}, {"part": "night", "date": "2030-02-10"}),
        # The check-in is always the one of today.
        ({"part": "checkin", "date": "2030-02-10"}, {"part": "checkin", "date": str(DAY)}),
        ({"part": "measurement"}, {"part": "measurement", "date": str(DAY)}),
        ({"part": "add_activity"}, {"part": "add_activity", "date": str(DAY)}),
        ({"part": "gear", "date": "2030-02-10"}, {"part": "gear"}),
        ({"part": "page", "page": "gear"}, {"part": "page", "page": "gear"}),
    ],
)
def test_a_part_is_shown_for_fixed_days(rt, args, shown):  # noqa: F811
    item = _ask(rt, args)
    assert item["ok"] and "write" not in item
    assert item["result"] == {"kind": "part", **shown}


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"part": "made-up"},
        {"part": "day", "date": "tomorrow"},
        {"part": "page", "page": "made-up"},
        {"part": "activity"},
        {"part": "activity", "id": "files:made-up"},
        {"part": "activities", "date": "2030-01-01", "end": "2030-03-01"},
        {"part": "activities", "date": "2030-02-10", "end": "2030-02-01"},
    ],
)
def test_what_does_not_exist_is_an_error_for_the_coach(rt, args):  # noqa: F811
    item = _ask(rt, args)
    assert not item["ok"] and "result" not in item


def test_a_proposed_threshold_stands_under_the_answer(rt):  # noqa: F811
    with pytest.raises(ValueError, match="no threshold proposal"):
        chat_show.show(rt.engine, None, {"part": "threshold"}, {}, DAY)
    given = {"sport": "run", "metric": "lthr", "value": 166, "unit": "bpm", "summary": "Na je test"}
    enable(rt)
    fake = FakeModel(
        tool_use("vibesynergy_coach_threshold_propose", {**given, "idempotency_key": "made-up"}),
        said("Kijk maar."),
    )
    chat.send(rt, "Ik heb getest", client=fake, background=False)
    [item] = [i for i in last_answer(rt)["tools"] if i.get("result")]
    ids = thresholds.open_proposals(rt.engine)
    assert len(ids) == 1 and item["waiting"] and item["write"]
    assert item["result"] == {"kind": "part", "part": "threshold", "ids": ids}
    # Asked for later, it is the same one; once decided there is nothing to show.
    assert _ask(rt, {"part": "threshold"})["result"]["ids"] == ids
    thresholds.accept(rt.engine, ids[0])
    assert thresholds.open_proposals(rt.engine) == []


def test_every_tab_of_the_menu_can_be_opened():
    """A new page in a home of the menu is a page the chat can point to, and is in its prompt."""
    nav = (ROOT / "src/vibesynergy/portal/static/js/nav.js").read_text(encoding="utf-8")
    homes = nav[nav.index("export const HOMES") : nav.index("export const INSIGHT")]
    tabs = set(re.findall(r'\btab\("([a-z]+)"', homes))
    assert len(tabs) > 15
    assert tabs | {"settings"} == set(chat_show.PAGES)
    prompt = (ROOT / "docs/coach-prompts/chat.md").read_text(encoding="utf-8")
    assert [p for p in chat_show.PAGES if f"`{p}`" not in prompt] == []
