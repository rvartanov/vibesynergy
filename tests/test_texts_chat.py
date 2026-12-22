"""The "texts" function of the chat (#665): its pinned tools, the form's default, a proposal
saved at once or held when saving would send it, and the card's page data. Synthetic data;
the model is a scripted fake."""

from __future__ import annotations

from datetime import timedelta

import pytest
from test_chat import DAY, NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze, portal, rt  # noqa: F401
from test_evidence import put

from vibesynergy.coach_runner import chat, functions
from vibesynergy.model import Activity
from vibesynergy.query import chat as chat_q
from vibesynergy.query import text_sync, workout_page, workout_texts

ID = "garmin:example"


@pytest.fixture
def run(rt):  # noqa: F811
    put(rt, "garmin", Activity("example", NOW, DAY, "running", name="Synthetic run"))
    return rt


def propose(rt, monkeypatch, public="Windy and good."):  # noqa: F811
    enable(rt)
    fake = FakeModel(
        tool_use("chat_texts_propose", {"activity_id": ID, "public": public}),
        said("Klaar."),
    )
    form = {"function": "texts", "answers": {"activity_id": ID, "tone": "short"}}
    chat.send(rt, "Schrijf iets.", form=form, client=fake, background=False)
    answer = chat_q.last_answer(rt.engine, chat_q.main_session(rt.engine)["id"], 10**9)
    return fake, next(i for i in answer["tools"] if i["tool"] == "chat_texts_propose")


def test_the_tools_are_pinned_and_the_chat_writes_through_its_own(run):
    assert functions.TEXTS.tools == {
        "vibesynergy_activity_texts",
        "vibesynergy_activity_set_texts",
        "vibesynergy_activity_restore_text",
        "vibesynergy_activity_publication_preview",
    }
    offered = chat.function_tools(functions.TEXTS)
    assert not offered & chat.TEXTS_REPLACED
    assert "vibesynergy_activity_publish" not in offered
    names = [d["name"] for d in chat.local_definitions(functions.TEXTS)]
    assert names == ["chat_texts_propose", "chat_function_start", "chat_function_end"]


def test_the_form_defaults_to_the_latest_activity_not_yet_published(run, monkeypatch):
    earlier = NOW - timedelta(days=1)
    put(run, "garmin", Activity("older", earlier, DAY - timedelta(days=1), "running"))
    assert functions.form(run, "texts", DAY)["prefill"]["activity_id"] == ID
    monkeypatch.setattr(
        workout_page,
        "publish_state",
        lambda _rt, activity_id, **kw: {"state": "published" if activity_id == ID else "off"},
    )
    assert functions.form(run, "texts", DAY)["prefill"]["activity_id"] == "garmin:older"


def test_a_proposal_is_saved_at_once_when_nothing_is_sent(run, monkeypatch):
    fake, item = propose(run, monkeypatch)
    assert item["result"]["saved"] is True
    assert item["result"]["texts"] == {"public": "Windy and good."}
    assert item["result"]["before"] == {"public": ""}
    assert workout_texts.texts(run.engine, ID)["public"]["text"] == "Windy and good."
    assert "verstuurt niets" in str(fake.requests[0]["system"])


def test_a_proposal_that_would_be_sent_waits_for_the_athlete(run, monkeypatch):
    monkeypatch.setattr(text_sync, "goes_out", lambda _rt, activity_id: True)
    fake, item = propose(run, monkeypatch)
    assert item["result"]["saved"] is False
    assert workout_texts.texts(run.engine, ID)["public"]["text"] == ""
    assert "eerst tonen" in str(fake.requests[0]["system"])
    page = portal(run).get("/api/activity-texts", params={"id": ID}).json()["data"]
    assert page["goes_out"] is True


def test_goes_out_needs_the_sync_and_a_published_workout(run, monkeypatch):
    assert text_sync.goes_out(run, ID) is False
    monkeypatch.setattr(text_sync, "enabled", lambda _rt: True)
    assert text_sync.goes_out(run, ID) is False
    monkeypatch.setattr(text_sync, "_published_groups", lambda conn, refs: set(refs))
    assert text_sync.goes_out(run, ID) is True


def test_block_markers_and_other_functions_are_refused(run):
    item: dict = {}
    _, failed = chat.propose_texts(run, functions.WORKOUT, {"activity_id": ID, "public": "x"}, item)
    assert failed
    _, failed = chat.propose_texts(
        run, functions.TEXTS, {"activity_id": ID, "public": "<*VibeSynergy*>\nx\n<* end *>"}, item
    )
    assert failed
    assert item == {}
