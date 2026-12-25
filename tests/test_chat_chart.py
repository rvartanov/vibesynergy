"""A chart under an answer in the chat (#1046): the AI coach chooses what to show, the app
keeps only which metrics and dates. Synthetic data; the model is a scripted fake."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from test_analysis import _put
from test_chat import DAY, FakeModel, enable, said, tool_use
from test_chat_functions import freeze, portal, rt  # noqa: F401

from vibesynergy.coach_runner import chat, chat_chart
from vibesynergy.derive import unify
from vibesynergy.model import DailyMetric
from vibesynergy.query import chat as chat_q

METRIC = "hrv.night_avg"


def fill(runtime, days: int = 60, metric: str = METRIC, unit: str = "ms") -> None:
    _put(
        runtime,
        "garmin",
        *[DailyMetric(DAY - timedelta(days=n), metric, 50 + n % 7, unit) for n in range(days)],
    )
    unify.rebuild(runtime.engine)


def _ask(rt, args: dict) -> tuple[FakeModel, dict]:  # noqa: F811
    enable(rt)
    fake = FakeModel(tool_use(chat_chart.TOOL, args), said("Stabiel."))
    chat.send(rt, "Hoe gaat het met mijn HRV?", client=fake, background=False)
    answer = chat_q.last_answer(rt.engine, chat_q.main_session(rt.engine)["id"], 10**9)
    return fake, next(i for i in answer["tools"] if i["tool"] == chat_chart.TOOL)


def test_the_answer_keeps_what_to_draw_and_no_values(rt):  # noqa: F811
    fill(rt)
    fake, item = _ask(rt, {"metrics": [METRIC], "period": "last_28d"})
    assert item["ok"] and "write" not in item
    result = item["result"]
    assert (result["kind"], result["end"]) == ("chart", DAY.isoformat())
    assert result["start"] == (DAY - timedelta(days=27)).isoformat()
    assert [m["id"] for m in result["metrics"]] == [METRIC]
    assert set(result) == {"kind", "start", "end", "metrics"}
    assert '\\"n\\": 28' in json.dumps(fake.requests[1]["messages"])  # it knows what is shown


def test_all_time_starts_at_the_first_value(rt):  # noqa: F811
    fill(rt, 10)
    _, item = _ask(rt, {"metrics": [METRIC], "period": "all"})
    assert item["result"]["start"] == (DAY - timedelta(days=9)).isoformat()


def test_a_metric_without_values_is_left_out(rt):  # noqa: F811
    fill(rt)
    fake, item = _ask(rt, {"metrics": [METRIC, "body.weight"]})
    assert [m["id"] for m in item["result"]["metrics"]] == [METRIC]
    assert "no_values" in str(fake.requests[1]["messages"])


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"metrics": []},
        {"metrics": "hrv.night_avg"},
        {"metrics": ["made.up"]},
        {"metrics": [METRIC], "period": "someday"},
        {"metrics": [METRIC], "start": "2020-01-01", "end": "2020-02-01"},
        {"metrics": [METRIC, "hr.resting", "sleep.score", "body.weight"]},
    ],
)
def test_what_cannot_be_shown_says_so_and_shows_nothing(rt, args):  # noqa: F811
    fill(rt)
    _, item = _ask(rt, args)
    assert item["ok"] is False and "result" not in item
