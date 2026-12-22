"""What the chat can change about a done activity: its purpose and effort (shown under the
answer with the page where they are changed back), and the athlete's correction of the
public insight, which queues the rewrite. Synthetic data; the model is a scripted fake."""

from __future__ import annotations

import json

import pytest
from test_chat import DAY, NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze, portal, rt  # noqa: F401
from test_evidence import put

from vibesynergy.coach_runner import chat, context, insight_rewrite
from vibesynergy.model import Activity
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_changes, coach_workouts, session_purpose, workout_texts

ID = "garmin:example"
FIX = "This was a session of long tempo blocks, not an easy run."


@pytest.fixture
def run(rt):  # noqa: F811
    put(rt, "garmin", Activity("example", NOW, DAY, "running", name="Synthetic run"))
    return rt


def _answer(rt, fake, text="Dat was een training die ik gaf."):  # noqa: F811
    enable(rt)
    chat.send(rt, text, client=fake, background=False)
    return chat_q.last_answer(rt.engine, chat_q.main_session(rt.engine)["id"], 10**9)


def test_the_chat_sets_the_purpose_and_shows_it_with_its_page(run):
    fake = FakeModel(
        tool_use("vibesynergy_activity_set_purpose", {"id": ID, "purpose": "coached_by_me"}),
        said("Vastgelegd."),
    )
    answer = _answer(run, fake)
    (item,) = [i for i in answer["tools"] if i["tool"] == "vibesynergy_activity_set_purpose"]
    assert item["ok"] and item["write"]
    assert item["link"] == f"#/activity/{ID}" and item["undo"] == {"link": f"#/activity/{ID}"}
    assert item["what"] == {
        "kind": "activity",
        "action": "change",
        "key": f"activity:{ID}",
        "name": "Synthetic run",
        "sport": "running",
        "date": DAY.isoformat(),
        "fields": [{"field": "purpose", "to": "coached_by_me"}],
    }
    with run.engine.connect() as conn:
        assert session_purpose._overrides(conn) == {ID: "coached_by_me"}
    (entry,) = chat_changes.group(answer["tools"])["entries"]
    assert entry["kind"] == "activity" and entry["page_undo"] is True
    assert entry["fields"] == [{"field": "purpose", "to": "coached_by_me"}]


def test_effort_and_purpose_of_one_activity_are_one_entry():
    purpose = chat_changes.describe(
        None, "vibesynergy_activity_set_purpose", {"id": ID, "purpose": None}, {}
    )
    effort = chat_changes.describe(
        None, "vibesynergy_activity_set_effort", {"id": ID, "rpe": 6}, {}
    )
    assert purpose["fields"] == [{"field": "purpose", "to": "auto"}]
    assert effort["fields"] == [{"field": "rpe", "to": 6}]
    items = [
        {"tool": "t", "ok": True, "write": True, "what": {**what, "key": "activity:x"}}
        for what in (purpose, effort)
    ]
    (entry,) = chat_changes.group(items)["entries"]
    assert [f["field"] for f in entry["fields"]] == ["purpose", "rpe"]


def _insight(rt, text="Easy run in zone 2."):  # noqa: F811
    return coach_workouts.coach_write(
        rt.engine,
        summary="Private summary.",
        entry_type="activity_assessment",
        idempotency_key=f"insight-{ID}",
        for_date=DAY,
        activity_id=ID,
        public_insight=text,
    )


def test_the_insight_tool_is_always_offered_and_needs_an_insight(run):
    fake = FakeModel(
        tool_use("chat_insight_correct", {"activity_id": ID, "correction": FIX}), said("Ok.")
    )
    answer = _answer(run, fake, "Het inzicht klopt niet.")
    assert "chat_insight_correct" in [d["name"] for d in fake.requests[0]["tools"]]
    (item,) = [i for i in answer["tools"] if i["tool"] == "chat_insight_correct"]
    assert item["ok"] is False and "write" not in item
    assert workout_texts.corrections(run.engine, ID) == []


def test_a_correction_from_the_chat_is_stored_and_queues_the_rewrite(run, monkeypatch):
    _insight(run)
    queued = []
    monkeypatch.setattr(insight_rewrite, "queue_now", lambda _rt, group: queued.append(group) or 7)
    item: dict = {"tool": "chat_insight_correct", "ok": True}
    text, failed = chat.correct_insight(run, {"activity_id": ID, "correction": FIX}, item)
    assert not failed and json.loads(text)["rewrite"] == "queued"
    assert queued == [ID]
    assert [c["text"] for c in workout_texts.corrections(run.engine, ID)] == [FIX]
    assert item["write"] and item["link"] == f"#/activity/{ID}"
    assert item["what"]["key"] == f"activity:{ID}:insight"
    assert item["what"]["fields"] == [{"field": "insight", "to": "rewrite"}]
    assert FIX not in json.dumps(item)  # the correction is private: not in the chat's item
    # The same words again change nothing and queue nothing.
    text, failed = chat.correct_insight(run, {"activity_id": ID, "correction": FIX}, {})
    assert not failed and json.loads(text)["saved"] is False and queued == [ID]
    # No words, or no such activity: refused.
    assert chat.correct_insight(run, {"activity_id": ID, "correction": " "}, {})[1]
    assert chat.correct_insight(run, {"activity_id": "garmin:none", "correction": FIX}, {})[1]


def test_the_block_version_is_stamped():
    assert context.VERSION >= 16
    assert context.BLOCKS["plan_match"].version == 3
