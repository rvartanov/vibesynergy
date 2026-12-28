"""The chat publishes a done activity only on the athlete's plain yes, and looks at lab results,
photos and videos (#995). Made-up data; nothing leaves the test."""

from __future__ import annotations

import base64
import json
from datetime import timedelta

import pytest
from sqlalchemy import update
from test_chat import enable, events_of, said, seen, send
from test_chat_tools import results, run_it
from test_coach_runner import FakeModel, tool_use
from test_publication import FakeProvider, ready
from test_workout_media import _act, picture

from vibesynergy.coach_runner import catalog, chat, chat_publish, functions, restart
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.query import chat as chat_q
from vibesynergy.query import (
    lab_results,
    publication,
    publication_insight,
    text_sync,
    workout_media,
    workout_texts,
)
from vibesynergy.store.schema import chat_message

ASKED = "Dit komt erop: 10 km."
WHERE = {"id": "garmin:1", "destination": "garmin"}


@pytest.fixture
def garmin(runtime, monkeypatch):
    enable(runtime)
    ready(runtime)
    fake = FakeProvider()
    monkeypatch.setattr(publication, "provider", lambda *_: fake)
    monkeypatch.setattr(publication, "targets", lambda _rt: ["garmin"])
    publication.preview(runtime, *WHERE.values())  # fills the plugin cache
    return fake


def offered(rt, words=ASKED, **more):
    model = FakeModel(tool_use(chat_publish.PREVIEW, {**WHERE, **more}, 1), said(words))
    _, answer = send(rt, model, "Zet mijn training op Garmin")
    assert answer["tools"][0]["ok"], answer
    return answer["tools"][0].get("publish")


def last_text(rt):
    with rt.engine.connect() as conn:
        return (
            conn.execute(
                chat_message.select()
                .where(chat_message.c.role == "assistant")
                .order_by(chat_message.c.id.desc())
            )
            .first()
            .text
        )


def publish(rt, offer, words="Ja, doe maar", page=None):
    call = {k: offer[k] for k in ("id", "destination", "language", "preview_version")}
    model = FakeModel(run_it("activity_publish", call), said("Klaar."))
    _, answer = send(rt, model, words, page=page or seen(rt))
    return answer["tools"][0], model


def test_his_yes_to_the_preview_publishes_exactly_that(runtime, garmin):
    offer = offered(runtime)
    assert not garmin.writes
    item, model = publish(runtime, offer)
    assert item["ok"], results(model, 1)
    assert len(garmin.writes) == 1
    assert item["write"] and item["what"]["action"] == "publish" and item["link"]
    # The next turn could make the call: the version is in the conversation.
    assert offer["preview_version"] in json.dumps(model.requests[0]["messages"])
    # One yes is one time: a later message that is no yes publishes nothing.
    item, _ = publish(runtime, offer, "Dank je")
    assert not item["ok"] and len(garmin.writes) == 1


@pytest.mark.parametrize(
    "words",
    ["Nee", "Ja, maar maak de tekst korter", "Ja?", "Ok, hoe laat train ik?", "Ja, op Strava", ""],
)
def test_anything_but_a_plain_yes_publishes_nothing(runtime, garmin, words):
    item, model = publish(runtime, offered(runtime), words or "Zet erop")
    assert not item["ok"] and "own yes" in results(model, 1)[0]
    assert not garmin.writes


def test_the_app_asks_the_question_itself(runtime, garmin, monkeypatch):
    seen_events = events_of(monkeypatch)
    offered(runtime)
    text = last_text(runtime)
    assert text == f"{ASKED}\n\nMag ik dit publiceren op Garmin?"
    assert "".join(d["text"] for e, d in seen_events if e == "delta").endswith("op Garmin?")


@pytest.mark.parametrize(
    "words",
    [
        "Zal ik dit van Garmin afhouden?",  # a yes would mean the opposite
        "Zal ik je training verplaatsen?",
        "Zal ik het op Garmin zetten? En zal ik morgen verplaatsen?",
        "Je hebt Garmin. Zal ik morgen een rustdag maken?",
    ],
)
def test_an_answer_with_a_question_of_its_own_offers_nothing(runtime, garmin, words):
    version = publication.preview(runtime, *WHERE.values())["preview_version"]
    assert offered(runtime, words) is None and last_text(runtime) == words
    item, _ = publish(runtime, {**WHERE, "language": "en", "preview_version": version}, "Ja")
    assert not item["ok"] and not garmin.writes


def test_a_yes_from_a_page_that_ran_behind_publishes_nothing(runtime, garmin):
    offered(runtime)
    behind = seen(runtime)
    offer = offered(runtime)  # asked again, from another device
    assert not publish(runtime, offer, "Ja", page=behind)[0]["ok"]
    offer = offered(runtime)
    assert not publish(runtime, offer, "Ja", page={"hash": "#/"})[0]["ok"]
    assert not garmin.writes


def test_a_place_switched_on_after_the_question_needs_a_new_one(runtime, garmin, monkeypatch):
    offer = offered(runtime)
    monkeypatch.setattr(publication, "targets", lambda _rt: ["strava", "garmin"])
    assert not publish(runtime, offer, "Ja")[0]["ok"] and not garmin.writes


def test_own_text_that_goes_along_is_in_the_question(runtime, garmin, monkeypatch):
    monkeypatch.setattr(text_sync, "enabled", lambda _rt: True)
    monkeypatch.setattr(text_sync, "after_publish", lambda *a, **k: {})
    workout_texts.set_texts(runtime.engine, "garmin:1", public="Mooie ronde.")
    writes = len(garmin.writes)
    along = text_sync.going_along(runtime, "garmin:1", clients={"garmin": garmin})
    assert along["texts"]["public"].startswith("Mooie ronde.") and len(garmin.writes) == writes
    offer = offered(runtime)
    assert offer["along"] == along["version"]
    workout_texts.set_texts(runtime.engine, "garmin:1", public="Toch anders.")
    assert not publish(runtime, offer, "Ja")[0]["ok"] and not garmin.writes
    offer = offered(runtime)
    assert publish(runtime, offer, "Ja")[0]["ok"]


def test_the_same_turn_another_version_or_an_old_question_publishes_nothing(runtime, garmin):
    version = publication.preview(runtime, *WHERE.values())["preview_version"]
    model = FakeModel(
        tool_use(chat_publish.PREVIEW, WHERE, 1),
        run_it("activity_publish", {**WHERE, "preview_version": version}, 2),
        said("Klaar."),
    )
    _, answer = send(runtime, model, "Ja")
    assert [t["ok"] for t in answer["tools"]] == [True, False]
    offer = offered(runtime)
    assert not publish(runtime, {**offer, "preview_version": "other"})[0]["ok"]
    offer = offered(runtime)
    with runtime.engine.begin() as conn:
        rows = conn.execute(chat_message.select()).mappings().all()
        for row in rows:
            conn.execute(
                update(chat_message)
                .where(chat_message.c.id == row["id"])
                .values(updated_at=row["updated_at"] - timedelta(hours=13))
            )
    assert not publish(runtime, offer)[0]["ok"]
    assert not garmin.writes


def test_a_broken_answer_offers_nothing(runtime, garmin):
    offer = offered(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(
            update(chat_message)
            .where(chat_message.c.role == "assistant")
            .values(status=chat_q.STOPPED)
        )
    assert not publish(runtime, offer)[0]["ok"] and not garmin.writes


def test_the_question_names_every_place_the_text_goes_to(runtime, garmin, monkeypatch):
    monkeypatch.setattr(publication, "targets", lambda _rt: ["strava", "garmin"])
    offer = offered(runtime)
    assert offer["places"] == ["garmin", "strava"]
    assert last_text(runtime).endswith("Mag ik dit publiceren op Garmin en Strava?")
    assert not publish(runtime, offer, "Ja, op Garmin")[0]["ok"] and not garmin.writes


def test_the_text_sync_names_its_places_too(runtime, garmin, monkeypatch):
    monkeypatch.setattr(publication, "targets", lambda _rt: ["strava"])
    assert offered(runtime)["places"] == ["garmin"]
    monkeypatch.setattr(text_sync, "enabled", lambda _rt: True)
    assert offered(runtime)["places"] == ["garmin", "strava"]


@pytest.mark.parametrize("words", ["Ja", "ja graag!", "Oké, zet maar op Garmin.", "Yes please"])
def test_a_plain_yes(words):
    assert chat_publish.plain_yes(words, ["garmin"])


def test_the_chat_reads_lab_results_but_not_while_it_writes_public_text(runtime):
    enable(runtime)
    model = FakeModel(run_it("lab_results", {}), said("Geen uitslagen."))
    _, answer = send(runtime, model, "Hoe is mijn ferritine?")
    assert answer["tools"][0]["ok"] and "write" not in answer["tools"][0]
    assert json.loads(results(model, 1)[0])["data"]["results"] == []
    assert lab_results.TESTS
    texts = functions.FUNCTIONS["texts"]
    assert "vibesynergy_lab_results" not in chat.function_tools(texts)
    assert "vibesynergy_lab_results" in chat.function_tools(None)


def test_only_the_athlete_reads_an_answer_about_lab_results(runtime, monkeypatch):
    enable(runtime)
    monkeypatch.setattr(runner_settings, "DEFAULT_CHAT_HISTORY", 2)
    monkeypatch.setattr(chat, "SUMMARY_SLACK", 0)
    # A value no clock or date in the prompt can hold.
    model = FakeModel(run_it("lab_results", {}), said("Je waarde is 41,73."))
    send(runtime, model, "Hoe is mijn ferritine?")
    texts = [m["text"] for m in chat_q.history(runtime.engine)["messages"]]
    assert texts[-1] == chat_q.LAB_HIDDEN
    assert chat_q.page(runtime.engine, 1)["messages"][-1]["text"] == "Je waarde is 41,73."
    # Nor does the next turn or the summary read it: the coach looks a value up again.
    model = FakeModel(said("Graag gedaan."), said("Samengevat."))
    send(runtime, model, "Dank je")
    told = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
    assert "41,73" not in told and chat.LAB_LEFT_OUT in told
    folded = json.dumps(model.requests[1]["messages"], ensure_ascii=False)
    assert "41,73" not in folded and chat.LAB_LEFT_OUT in folded


def test_a_turn_that_read_lab_results_keeps_no_test_elsewhere(runtime):
    enable(runtime)
    note = {"text": "Ferritine 41, laag"}
    model = FakeModel(
        run_it("lab_results", {}, 1),
        run_it("add_note", note, 2),
        run_it("add_note", {"text": "Rustig aan deze week"}, 3),
        tool_use(chat.FUNCTION_START, {"function": "texts"}, 4),
        said("Klaar."),
    )
    _, answer = send(runtime, model, "Hoe is mijn ferritine?")
    assert [t["ok"] for t in answer["tools"]] == [True, False, True, False]
    # Without a lab read his own words go in the diary as before.
    _, answer = send(runtime, FakeModel(run_it("add_note", note), said("Klaar.")), "Noteer dat")
    assert answer["tools"][0]["ok"]


def test_every_tool_that_keeps_text_is_held_to_it(runtime):
    given = {"weeks": [{"note": "Ferritine 41, laag"}]}
    for name in ("vibesynergy_plan_concept_write", "vibesynergy_add_note", chat.EQUIPMENT_TOOL):
        assert chat.lab_refusal(runtime, name, given)
        assert chat.lab_refusal(runtime, name, {"note": "Rustige week"}) is None
    assert chat.lab_refusal(runtime, "vibesynergy_kb_search", {"query": "ferritine"}) is None
    assert chat.lab_refusal(runtime, "vibesynergy_add_note", {"text": "Labs:\nFerritine 41"})
    assert chat.lab_refusal(runtime, chat.PLAN_TOOL, {"reason": "ferritine laag"}) is None
    race = {"name": "Iron Trail 50K"}
    assert chat.lab_refusal(runtime, "vibesynergy_race_add", race) is None
    names = [name for name, _ in lab_results.TESTS.values()]
    for name in [*names, "Witte bloedcellen", "B12", "IJzer", "Vit D", "IJzervoorraad"]:
        assert publication_insight.names_lab_test(f"{name} 41", runtime.engine), name


def test_the_run_log_keeps_no_lab_result():
    kept = restart.call_record(chat_q.LAB_RESULTS, {}, '{"value": 41}', False)
    assert "41" not in json.dumps(kept)
    kept = restart.call_record("vibesynergy_add_note", {"text": "Ferritine 41"}, "no", True)
    assert "41" not in json.dumps(kept)


def look(rt, media_id):
    model = FakeModel(run_it("media_show", {"media_id": media_id}), said("Mooi."))
    _, answer = send(rt, model, "Wat zie je op de foto?")
    return answer["tools"][0], model.requests[1]["messages"][-1]["content"]


def test_the_chat_sees_a_photo(runtime, monkeypatch):
    enable(runtime)
    run = _act(runtime, "1", "garmin")
    added = workout_media.add(runtime.engine, runtime.raw.blobs, run, picture(1), author="portal")
    ident = added["media"]
    item, content = look(runtime, ident)
    assert item["ok"], content
    assert [b["type"] for b in content] == ["tool_result", "text", "image"]
    assert base64.b64decode(content[2]["source"]["data"]).startswith(b"\xff\xd8\xff")
    monkeypatch.setattr(catalog, "reads_images", lambda *_: None)  # nobody knows
    _, content = look(runtime, ident)
    assert [b["type"] for b in content] == ["tool_result"]
    assert "cannot look at pictures" in content[0]["content"]


def test_a_photo_from_strava_is_never_shown_to_the_ai(runtime):
    enable(runtime)
    run = _act(runtime, "1", "garmin")
    added = workout_media.add(
        runtime.engine,
        runtime.raw.blobs,
        run,
        picture(1),
        source="strava",
        origin=("photo-1", "activity-1"),
        author="sync",
    )
    item, content = look(runtime, added["media"])
    assert not item["ok"] and [b["type"] for b in content] == ["tool_result"]
