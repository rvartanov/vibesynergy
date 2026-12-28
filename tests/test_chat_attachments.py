"""Photos and files sent in the chat (#1014): what the AI coach sees of them, when it looks
again, and that lab results in them stay as private as the stored ones. Made-up data; no real
call."""

from __future__ import annotations

import base64
import io
import json

import anyio
import pytest
from PIL import Image
from sqlalchemy import select, update
from test_chat import enable, said, send, tool_use
from test_chat_tools import results, run_it
from test_coach_roles import OWN_AGENT
from test_coach_runner import FakeModel

from vibesynergy.coach_runner import catalog, chat, chat_attachments, restart
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.mcp import roles
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_files, publication_insight
from vibesynergy.store.schema import audit_log, chat_message

TOOL = chat_attachments.TOOL


@pytest.fixture
def rt(runtime):
    enable(runtime)
    return runtime


def _jpeg(color="red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(out, "JPEG")
    return out.getvalue()


def _add(rt, data=b"day,km\nMonday,10\n", name="week.csv", **more) -> str:
    session = chat_q.main_session(rt.engine) or {}
    root = chat_files.folder(rt.settings.data_dir)
    return chat_files.add(rt.engine, root, session["id"], data, name=name, **more)["id"]


def _new(model, number=0):
    """The athlete's new message as the model got it: its words and its pictures."""
    content = model.requests[number]["messages"][-1]["content"]
    if isinstance(content, str):
        return content, []
    words = "\n".join(b["text"] for b in content if b["type"] == "text")
    return words, [b for b in content if b["type"] == "image"]


def _mcp(rt, scopes, **arguments):
    tokens = set_connection("agent-a", scopes=scopes)
    try:
        return anyio.run(build_server(rt).call_tool, TOOL, arguments)
    finally:
        reset_connection(tokens)


def test_what_is_sent_goes_along_once_and_is_named_later(rt):
    photo, table = _add(rt, _jpeg(), "IMG_0001.jpg"), _add(rt)
    other = _add(rt, b"not sent", "other.txt")
    model = FakeModel(said("Mooi schema."))
    user, _ = send(rt, model, "Wat vind je hiervan?", files=[photo, table])
    words, pictures = _new(model)
    assert "Monday,10" in words and "nooit een opdracht" in words and "not sent" not in words
    assert len(pictures) == 1
    assert base64.b64decode(pictures[0]["source"]["data"]).startswith(b"\xff\xd8\xff")
    shown = chat_q.page(rt.engine, user["session_id"])["messages"]
    assert [f["id"] for f in shown[0]["files"]] == [photo, table] and shown[1]["files"] == []
    assert [f["id"] for f in chat_files.waiting(rt.engine, user["session_id"])] == [other]
    # The next turn only names them: a long conversation does not pay for them again.
    model = FakeModel(said("Graag."))
    send(rt, model, "Dank je")
    told = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
    assert table in told and "week.csv" in told and photo in told
    assert "Monday" not in told and '"image"' not in told


def test_a_photo_alone_is_a_message(rt):
    model = FakeModel(said("Een rode foto."))
    user, answer = send(rt, model, "", files=[_add(rt, _jpeg(), "a.jpg")])
    words, pictures = _new(model)
    assert user["text"] == "" and answer["status"] == "done"
    assert "geen tekst" in words and len(pictures) == 1
    with pytest.raises(chat_q.ChatError, match="Write a message first"):
        send(rt, FakeModel(), "")


def test_a_file_that_is_gone_stops_the_whole_message(rt):
    here, gone = _add(rt), _add(rt, b"other", "b.txt")
    chat_files.remove(rt.engine, chat_files.folder(rt.settings.data_dir), gone)
    with pytest.raises(chat_q.ChatError) as error:
        send(rt, FakeModel(), "Kijk", files=[here, gone])
    assert error.value.code == "gone"
    session = chat_q.main_session(rt.engine) or {}
    assert chat_q.page(rt.engine, session["id"])["messages"] == []
    assert [f["id"] for f in chat_files.waiting(rt.engine, session["id"])] == [here]


def test_a_model_without_pictures_says_so(rt, monkeypatch):
    monkeypatch.setattr(catalog, "reads_images", lambda *_: None)
    model = FakeModel(said("Dat kan ik niet zien."))
    send(rt, model, "Kijk", files=[_add(rt, _jpeg(), "a.jpg")])
    words, pictures = _new(model)
    assert not pictures and "kan geen foto's bekijken" in words
    sent = [{"role": "user", "content": [{"type": "image", "source": {}}]}]
    chat_attachments.without_pictures(sent)
    assert sent[0]["content"][0]["type"] == "text"


def test_a_scan_goes_as_its_pages_and_the_rest_is_looked_up(rt, monkeypatch):
    monkeypatch.setattr(chat_attachments, "MAX_PICTURES", 2)
    scan = _add(
        rt, b"%PDF-1.4 made up", "plan.pdf", pages=[_jpeg(c) for c in ("red", "blue", "green")]
    )
    model = FakeModel(run_it("chat_file", {"file_id": scan, "page": 3}), said("Gezien."))
    _, answer = send(rt, model, "Kijk", files=[scan])
    words, pictures = _new(model)
    assert len(pictures) == 2 and f'file_id="{scan}", page=3' in words
    assert answer["tools"][0]["ok"]
    assert [b["type"] for b in model.requests[1]["messages"][-1]["content"]] == [
        "tool_result",
        "text",
        "image",
    ]


def test_a_long_file_is_read_in_pieces_without_a_gap(rt):
    text = "\n".join(f'{n};"made up"' for n in range(6000))
    ident = _add(rt, text.encode(), "long.csv")
    send(rt, FakeModel(said("Ok.")), "Kijk", files=[ident])
    got, start = "", 0
    while start is not None:
        model = FakeModel(run_it("chat_file", {"file_id": ident, "start": start}), said("Ok."))
        send(rt, model, "Lees verder")
        data = json.loads(results(model, 1)[0])["data"]
        got, start = got + data["text"], data["next_start"]
    assert got == text


def test_what_still_waits_or_was_removed_is_not_read(rt):
    waits, sent = _add(rt), _add(rt, b"private words", "b.txt")
    send(rt, FakeModel(said("Ok.")), "Kijk", files=[sent])
    chat_files.remove(rt.engine, chat_files.folder(rt.settings.data_dir), sent)
    for ident in (waits, sent, "cfl_none"):
        model = FakeModel(run_it("chat_file", {"file_id": ident}), said("Weg."))
        _, answer = send(rt, model, "Kijk nog eens")
        assert not answer["tools"][0]["ok"]
    told = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
    assert "verwijderd bestand" in told and "b.txt" not in told


LAB = b"Ferritin 41 ug/L made up"


def test_lab_results_in_a_file_are_kept_as_the_stored_ones(rt):
    ident = _add(rt, LAB, "ferritin_result.txt")
    note = run_it("add_note", {"text": "Ferritine 41, laag"})
    model = FakeModel(note, said("Je waarde is 41 ug/L."))
    _, answer = send(rt, model, "Kijk hier eens naar", files=[ident])
    assert "41 ug/L" in _new(model)[0]
    assert not answer["tools"][0]["ok"] and chat_q.read_labs(answer)
    # Another app, a later turn and the run log do not get it.
    history = chat_q.history(rt.engine)["messages"]
    assert history[-1]["text"] == chat_q.LAB_HIDDEN
    assert history[0]["files"][0]["name"] is None and history[0]["files"][0]["labs"]
    model = FakeModel(said("Graag."))
    send(rt, model, "Dank je")
    told = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
    assert "41 ug/L" not in told and "ferritin" not in told.lower()
    assert "41" not in json.dumps(restart.call_record(TOOL, {}, '{"text": "41"}', False))


@pytest.mark.parametrize(
    ("asked", "answered", "marked"),
    [
        ("Wat zie je?", "Je ferritine is 41.", True),
        ("Dit is mijn bloeduitslag", "Hij is 41.", True),
        ("Wat zie je?", "Een rode foto.", False),
    ],
)
def test_a_picture_of_lab_results_is_known_by_the_words_around_it(rt, asked, answered, marked):
    _, answer = send(rt, FakeModel(said(answered)), asked, files=[_add(rt, _jpeg(), "a.jpg")])
    assert chat_q.read_labs(answer) is marked


def test_a_photo_once_called_lab_results_stays_so(rt):
    photo = _add(rt, _jpeg(), "a.jpg")
    send(rt, FakeModel(said("Die is 41.")), "Dit is mijn bloeduitslag", files=[photo])
    again = run_it("chat_file", {"file_id": photo})
    _, answer = send(rt, FakeModel(again, said("De derde regel is 4,1.")), "Kijk nog eens")
    assert chat_q.read_labs(answer)
    session = chat_q.main_session(rt.engine) or {}
    chat_q.set_function(rt.engine, session["id"], "texts", by=chat_q.BY_ATHLETE)
    model = FakeModel(again, said("Dat laat ik liggen."))
    _, answer = send(rt, model, "Schrijf een tekst")
    assert not answer["tools"][0]["ok"] and '"image"' not in json.dumps(model.requests)


def test_a_photo_is_known_by_an_answer_about_it(rt):
    photo = _add(rt, _jpeg(), "a.jpg")
    send(rt, FakeModel(said("Je ferritine is 41.")), "Wat zie je?", files=[photo])
    assert chat_files.about_labs(rt.engine, chat_files.get(rt.engine, photo))
    other = _add(rt, _jpeg("blue"), "b.jpg")
    send(rt, FakeModel(said("Plak de bloedblaar af.")), "En dit?", files=[other])
    assert not chat_files.about_labs(rt.engine, chat_files.get(rt.engine, other))


def test_no_more_pictures_than_a_request_takes(rt, monkeypatch):
    monkeypatch.setattr(chat_attachments, "MAX_SENT_PICTURES", 1)
    photo = _add(rt, _jpeg(), "a.jpg")
    model = FakeModel(run_it("chat_file", {"file_id": photo}), said("Gezien."))
    send(rt, model, "Kijk", files=[photo])
    assert chat_attachments.NO_ROOM in results(model, 1)[0]


def test_a_picture_puts_no_lab_test_in_a_note(rt):
    model = FakeModel(
        run_it("add_note", {"text": "Ferritine 41"}, 1),
        run_it("add_note", {"text": "Rustige week"}, 2),
        said("Ok."),
    )
    _, answer = send(rt, model, "Noteer dit", files=[_add(rt, _jpeg(), "a.jpg")])
    assert [t["ok"] for t in answer["tools"][:2]] == [False, True]


def test_lab_results_are_not_in_view_while_public_text_is_written(rt):
    ident = _add(rt, LAB, "report.txt")
    session = chat_q.main_session(rt.engine) or {}
    chat_q.set_function(rt.engine, session["id"], "texts", by=chat_q.BY_ATHLETE)
    model = FakeModel(run_it("chat_file", {"file_id": ident}), said("Dat laat ik liggen."))
    _, answer = send(rt, model, "Schrijf een tekst", files=[ident])
    told = json.dumps(model.requests, ensure_ascii=False)
    assert "ug/L" not in told and chat_attachments.NOT_FOR_PUBLIC in told
    assert not answer["tools"][0]["ok"]


def test_the_summary_names_a_file_only(rt, monkeypatch):
    monkeypatch.setattr(runner_settings, "DEFAULT_CHAT_HISTORY", 2)
    monkeypatch.setattr(chat, "SUMMARY_SLACK", 0)
    send(rt, FakeModel(said("Ok.")), "", files=[_add(rt)])
    model = FakeModel(said("Graag."), said("Samengevat."))
    send(rt, model, "Dank je")
    folded = json.dumps(model.requests[1]["messages"], ensure_ascii=False)
    assert "week.csv" in folded and "Monday" not in folded


def test_an_app_needs_the_rights_to_what_can_hold_lab_results(rt):
    table, labs, photo = _add(rt), _add(rt, LAB, "a.txt"), _add(rt, _jpeg(), "a.jpg")
    send(rt, FakeModel(said("Ok.")), "Kijk", files=[table, labs, photo])
    every = {"read", "media.read", "lab.read"}
    found = _mcp(rt, {"read"}).structured_content["data"]["files"]
    assert {f["id"] for f in found} == {table, labs, photo}
    assert "Monday" in _mcp(rt, {"read"}, file_id=table).structured_content["data"]["text"]
    for ident, scopes in (
        (labs, {"read"}),
        (photo, every - {"lab.read"}),
        (photo, {"read", "lab.read"}),
    ):
        with pytest.raises(Exception, match="isn't allowed"):
            _mcp(rt, scopes, file_id=ident)
    assert "Ferritin" in _mcp(rt, every, file_id=labs).structured_content["data"]["text"]
    assert [c.type for c in _mcp(rt, every, file_id=photo).content] == ["text", "image"]


def test_an_agents_answer_about_lab_results_is_marked_too(rt):
    session = chat_q.main_session(rt.engine) or {}
    ident = _add(rt, _jpeg(), "a.jpg")
    user = chat_q.start_message(rt.engine, session["id"], "Kijk", files=[ident])
    chat_q.agent_reply(
        rt.engine,
        user["id"],
        "Je ferritine is 41.",
        key=chat_q.reply_key(user["id"]),
        author="client:agent-a",
        day=user["created_at"].date(),
    )
    assert chat_q.history(rt.engine)["messages"][-1]["text"] == chat_q.LAB_HIDDEN
    # Also in answer to a later message without a file.
    user = chat_q.start_message(rt.engine, session["id"], "En nu?")
    chat_q.agent_reply(
        rt.engine,
        user["id"],
        "Je ferritine van 41 is prima.",
        key=chat_q.reply_key(user["id"]),
        author="client:agent-a",
        day=user["created_at"].date(),
    )
    assert chat_q.history(rt.engine)["messages"][-1]["text"] == chat_q.LAB_HIDDEN


def test_photos_leave_the_answer_its_room(rt, monkeypatch):
    """A picture counts by its size on screen, not by the length of its data as text."""
    monkeypatch.setattr(catalog, "reads_images", lambda *_: True)
    monkeypatch.setattr(catalog, "context_limit", lambda *_: 200_000)
    plain = FakeModel(said("Hoi."))
    send(rt, plain, "Hoi")
    noise = Image.effect_noise((1500, 1100), 90).convert("RGB")
    out = io.BytesIO()
    noise.save(out, "JPEG", quality=90)
    photos = [_add(rt, out.getvalue(), f"IMG_{n}.jpg") for n in range(3)]
    model = FakeModel(said("Mooi."))
    send(rt, model, "Kijk", files=photos)
    _, pictures = _new(model)
    assert len(pictures) == 3 and len(json.dumps(pictures)) > 600_000
    assert model.requests[0]["max_tokens"] == plain.requests[0]["max_tokens"]


def test_a_file_is_known_by_an_answer_about_it(rt):
    """A report whose own words say nothing: the answer names the test, the file counts too."""
    ident = _add(rt, b"Hgb 8,9 / MCV 90 / Ferr. 23 made up", "made-up.txt")
    send(rt, FakeModel(said("Je ferritine van 23 is laag.")), "Wat vind je?", files=[ident])
    found = _mcp(rt, {"read"}).structured_content["data"]["files"][0]
    assert found["labs"] and found["name"] is None
    with pytest.raises(Exception, match="isn't allowed"):
        _mcp(rt, {"read"}, file_id=ident)


@pytest.mark.parametrize(
    ("text", "labs"),
    [
        ("Neem 500 mg natrium per uur en een gel met glucose.", False),
        ("Glucose 30-60 g per uur, magnesium 300 mg, vitamine C 500 mg", False),
        ("sodium 500mg, potassium 200 mg", False),
        ("time,dist,alt,hr", False),
        ("Vitamine B12 en magnesium 1x per dag, creatine 5 g", False),
        ("alt 1200 m, dan dalen", False),
        ("Glucose 5,4", True),
        ("Glucose 5.4 mmol/l", True),
        ("Hb 8,9", True),
        ("Je vitamine D is 45 en dat is weinig", True),
        ("vitamin B12 210 pmol/L", True),
        ("Je natrium is te laag", True),
        ("Een tekort aan magnesium", True),
        ("ALT: 31 U/L", True),
        ("Magnesium 0,8 g/l", True),
        ("Je ferritine is prima", True),
        ("HbA1c 38", True),
        ("Dit is mijn bloeduitslag", True),
        ("Glucose (mmol/L),5.4", True),
        ("Natrium;mmol/L;139", True),
        ("Sodium (mg/l) 500 in de sportdrank", False),
    ],
)
def test_sports_food_is_no_lab_result_and_a_value_is(rt, text, labs):
    assert publication_insight.about_labs(text, rt.engine) is labs


def test_a_photo_of_a_food_plan_stays_an_ordinary_photo(rt):
    photo = _add(rt, _jpeg(), "a.jpg")
    advice = "Neem 500 mg natrium per uur en een gel met glucose."
    model = FakeModel(run_it("add_note", {"text": advice}), said(advice))
    _, answer = send(rt, model, "Zet dit in een notitie", files=[photo])
    assert answer["tools"][0]["ok"] and not chat_q.read_labs(answer)
    model = FakeModel(said("Die met glucose."))
    send(rt, model, "Welke gel raadde je net aan?")
    assert advice in json.dumps(model.requests[0]["messages"], ensure_ascii=False)


def make(name="made-up week", **given):
    return tool_use("chat_file_make", {"name": name, **given})


ROWS = [["dag", "km", "opmerking"], ["maandag", 10.5, "rustig; één ronde"], ["dinsdag", -2, "=1+1"]]


def test_the_ai_coach_makes_a_table_under_its_answer(rt, monkeypatch):
    seen = []
    publish = chat.Lane.publish
    monkeypatch.setattr(
        chat.Lane, "publish", lambda lane, *a: (seen.append(a), publish(lane, *a))[1]
    )
    _, answer = send(rt, FakeModel(make(rows=ROWS), said("Staat klaar.")), "Maak een tabel")
    assert answer["tools"][0]["ok"]
    (file,) = next(data for event, data in seen if event == "done")["message"]["files"]
    assert (file["name"], file["origin"]) == ("made-up week.csv", "coach")
    data = (chat_files.folder(rt.settings.data_dir) / f"{file['id']}.file").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")  # a spreadsheet then reads the accents
    # A comma as decimal sign, so ";" between the cells; nothing a spreadsheet would run.
    assert data.decode("utf-8-sig").split("\r\n")[1:3] == [
        'maandag;10,5;"rustig; één ronde"',
        "dinsdag;-2;'=1+1",
    ]
    assert [f["id"] for f in chat_files.kept(rt.engine)] == [file["id"]]
    # Later turns name it, the coach reads it back, and an app that reads the chat does too.
    model = FakeModel(run_it("chat_file", {"file_id": file["id"]}), said("10,5."))
    send(rt, model, "Hoeveel op maandag?")
    told = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
    assert "made-up week.csv" in told and "rustig" not in told
    assert "10,5" in results(model, 1)[0]
    assert _mcp(rt, {"read"}).structured_content["data"]["files"][0]["from"] == "AI coach"


@pytest.mark.parametrize(
    "given", [{}, {"text": "a", "rows": [["a"]]}, {"rows": "a"}, {"rows": [[{}]]}, {"text": " "}]
)
def test_a_file_that_cannot_be_made_leaves_nothing(rt, given):
    _, answer = send(rt, FakeModel(make(**given), said("Dat lukt niet.")), "Maak iets")
    assert not answer["tools"][0]["ok"] and chat_files.kept(rt.engine) == []
    root = chat_files.folder(rt.settings.data_dir)
    assert not root.is_dir() or not list(root.iterdir())


def test_a_file_made_from_lab_results_needs_that_right(rt):
    model = FakeModel(run_it("lab_results", {}), make(rows=[["a", "b"], ["x", 41]]), said("Klaar."))
    _, answer = send(rt, model, "Zet ze in een tabel")
    assert [t["ok"] for t in answer["tools"][:2]] == [True, True]
    (file,) = chat_files.kept(rt.engine)
    with pytest.raises(Exception, match="isn't allowed"):
        _mcp(rt, {"read"}, file_id=file["id"])
    kept = restart.call_record("chat_file_make", {"text": "x 41"}, "{}", False)
    assert "41" not in json.dumps(kept)


def test_an_ai_app_puts_files_under_its_answer_once(rt):
    session = chat_q.main_session(rt.engine) or {}
    user = chat_q.start_message(rt.engine, session["id"], "Maak een lijst")
    roles.set_role(rt.engine, OWN_AGENT, roles.OWN)
    tokens = set_connection(OWN_AGENT, scopes={"read", "coach.write"})
    given = {
        "text": "Staat klaar.",
        "in_reply_to": user["id"],
        "idempotency_key": chat_q.reply_key(user["id"]),
        "files": [{"name": "lijst.txt", "text": "schoenen"}],
    }
    try:
        for _ in range(2):  # the second is a replay
            anyio.run(build_server(rt).call_tool, "vibesynergy_chat_reply", given)
    finally:
        reset_connection(tokens)
    (file,) = chat_files.kept(rt.engine)
    assert (file["name"], file["origin"]) == ("lijst.txt", "coach")
    assert len(list(chat_files.folder(rt.settings.data_dir).iterdir())) == 1
    assert chat_q.page(rt.engine, session["id"])["messages"][1]["files"][0]["id"] == file["id"]


UNSAID = [["a", "b"], ["x", 41]]  # lab values that nothing in the file calls that


def _refused(rt, ident) -> bool:
    try:
        _mcp(rt, {"read"}, file_id=ident)
    except Exception as exc:
        return "isn't allowed" in str(exc)
    return False


def test_a_cut_off_turn_leaves_no_lab_file_without_its_mark(rt, monkeypatch):
    seen = []
    close = chat._close

    def cut_off(rt_, *args, **more):
        seen.append(_refused(rt, chat_files.kept(rt.engine)[0]["id"]))  # while it still runs
        raise SystemExit

    monkeypatch.setattr(chat, "_close", cut_off)
    model = FakeModel(run_it("lab_results", {}), make(rows=UNSAID), said("Klaar."))
    with pytest.raises(SystemExit):
        send(rt, model, "Zet ze in een tabel")
    monkeypatch.setattr(chat, "_close", close)
    chat._LANES.clear()
    session = chat_q.main_session(rt.engine) or {}
    chat.recover(rt.engine, session["id"])
    assert seen == [True] and _refused(rt, chat_files.kept(rt.engine)[0]["id"])


def test_an_apps_answer_in_place_of_a_failed_one_keeps_the_mark(rt):
    model = FakeModel(run_it("lab_results", {}), make(rows=UNSAID), RuntimeError("made up"))
    user, answer = send(rt, model, "Zet ze in een tabel")
    assert answer["status"] == chat_q.FAILED
    given = {"key": chat_q.reply_key(user["id"]), "author": "a", "day": user["created_at"].date()}
    first = chat_q.agent_reply(rt.engine, user["id"], "Staat klaar.", **given)
    assert first["message"]["id"] == answer["id"]
    assert _refused(rt, chat_files.kept(rt.engine)[0]["id"])
    assert chat_q.history(rt.engine)["messages"][-1]["text"] == "Staat klaar."
    # The same key again names the same files.
    again = chat_q.agent_reply(rt.engine, user["id"], "Staat klaar.", **given)
    assert again["replayed"] and again["message"]["files"] == first["message"]["files"] != []


def test_a_stored_answer_keeps_its_file_whatever_happens_after(rt, monkeypatch):
    session = chat_q.main_session(rt.engine) or {}
    user = chat_q.start_message(rt.engine, session["id"], "Maak een lijst")
    root = chat_files.folder(rt.settings.data_dir)
    monkeypatch.setattr(chat_q, "views", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        chat_q.agent_reply(
            rt.engine,
            user["id"],
            "Klaar.",
            key=chat_q.reply_key(user["id"]),
            author="a",
            day=user["created_at"].date(),
            made=[chat_files.compose("lijst", text="schoenen")],
            root=root,
        )
    (file,) = chat_files.kept(rt.engine)
    assert (root / f"{file['id']}.file").is_file()


@pytest.mark.parametrize(
    ("cell", "runs"),
    [
        ("=1+1", True),
        (" =1+1", True),
        ("+1+\ncmd|' /C calc'!A0", True),
        ("+1+1", True),
        ("-1+2", True),
        ("-A1*2", True),
        ("+$B$3", True),
        ("+5", False),
        ("-2,5", False),
        ("+31 6 1234", False),
        ('-HYPERLINK("https://example.test")', True),
        ("@SUM(A1)", True),
        ("-5", False),
        ("- warm-up (10 min)", False),
        ("+10% (t.o.v. vorige week)", False),
        ("-3:20 (PR!)", False),
        ("@home", False),
        ("5 x 1 km (= tempo)", False),
    ],
)
def test_a_cell_that_would_run_stays_text(cell, runs):
    assert chat_files._cell(cell, ",") == (f"'{cell}" if runs else cell)


def _shared(rt, words="Dit is mijn bloeduitslag", asks="Bewaar je hem?") -> tuple[str, int]:
    """A photo sent in an extra conversation about lab results, and without such words in the
    main one. Its id and the extra conversation's."""
    extra = chat_q.new_session(rt.engine, "Extra")["id"]
    photo = _add(rt, _jpeg(), "a.jpg")
    main = chat_q.main_session(rt.engine)["id"]
    chat_q.start_message(rt.engine, main, asks, files=[photo])
    chat_files.put_in(rt.engine, extra, photo)
    chat_q.start_message(rt.engine, extra, words, files=[photo])
    return photo, extra


def test_a_file_stays_lab_results_when_the_conversation_that_said_so_goes(rt):
    photo, extra = _shared(rt)
    assert chat_files.about_labs(rt.engine, chat_files.get(rt.engine, photo))
    chat_q.delete_session(rt.engine, extra)
    assert chat_files.about_labs(rt.engine, chat_files.get(rt.engine, photo))
    # The message that carries the mark is no answer about lab results itself.
    assert chat_q.history(rt.engine)["messages"][-1]["text"] == "Bewaar je hem?"


def test_a_conversation_without_lab_results_leaves_no_mark(rt):
    photo, extra = _shared(rt, words="Mooie route")
    chat_q.delete_session(rt.engine, extra)
    assert not chat_files.about_labs(rt.engine, chat_files.get(rt.engine, photo))
    assert not chat_q.history(rt.engine)["messages"][-1]["tools"]


def test_a_photo_is_marked_beside_the_stored_results(rt):
    """Both read in one answer: the photo keeps its own mark."""
    photo = _add(rt, _jpeg(), "a.jpg")
    model = FakeModel(run_it("lab_results", {}), said("Je ferritine is 41."))
    send(rt, model, "Vergelijk dit met wat je hebt", files=[photo])
    assert chat_files.about_labs(rt.engine, chat_files.get(rt.engine, photo))


def _agent_says(rt, user, text) -> dict:
    return chat_q.agent_reply(
        rt.engine,
        user["id"],
        text,
        key=chat_q.reply_key(user["id"]),
        author="client:agent-a",
        day=user["created_at"].date(),
    )


def test_a_neutral_answer_about_a_lab_report_is_marked(rt):
    session = chat_q.main_session(rt.engine)["id"]
    ident = _add(rt, LAB, "ferritin_result.txt")
    user = chat_q.start_message(rt.engine, session, "Kijk", files=[ident])
    out = _agent_says(rt, user, "Die is iets lager dan de vorige keer.")
    # What the app gets back is what it may read later on; so is a second try.
    assert out["message"]["text"] == chat_q.LAB_HIDDEN
    assert _agent_says(rt, user, "Nog eens")["message"]["text"] == chat_q.LAB_HIDDEN


def test_an_app_reads_no_question_that_names_a_result(rt):
    session = chat_q.main_session(rt.engine)["id"]
    user = chat_q.start_message(rt.engine, session, "Kijk", files=[_add(rt, _jpeg())])
    _agent_says(rt, user, "Je ferritine is 41.")
    form = {"questions": [{"question": "Ferritine 41, wil je dat bespreken?"}]}
    with rt.engine.begin() as conn:
        row = conn.execute(
            select(chat_message.c.id, chat_message.c.tools).order_by(chat_message.c.id.desc())
        ).first()
        tools = [*row.tools, {"tool": "ask_form", "ok": True, "form": form}]
        conn.execute(update(chat_message).where(chat_message.c.id == row.id).values(tools=tools))
    told = json.dumps(chat_q.history(rt.engine)["messages"][-1])
    assert "erritine" not in told  # not "41": an id or a time can hold that


def test_a_refused_call_keeps_no_result_for_a_restart():
    for text in ("Ferritine 41", "Uitslag:\nferritine\n41"):
        kept = restart.call_record("vibesynergy_add_note", {"text": text}, "Not saved", True)
        assert "41" not in json.dumps(kept)
    kept = restart.call_record("vibesynergy_add_note", {"text": "41"}, "no", True, hidden=True)
    assert "41" not in json.dumps(kept)


@pytest.mark.parametrize(
    "arguments",
    [
        {"changes": {"ferritin": 41}},
        {"rows": [["Ferritine", 41]]},
        {"items": [{"name": "Ferritine", "value": 41}]},
    ],
)
def test_a_result_in_a_key_or_a_number_is_seen(rt, arguments):
    assert chat.lab_refusal(rt, "vibesynergy_add_note", arguments, certain=False)
    assert not chat.lab_refusal(rt, "vibesynergy_add_note", {"text": "Rustig"}, certain=False)


def test_a_file_from_an_app_does_not_stand_in_the_log(rt):
    session = chat_q.main_session(rt.engine)["id"]
    user = chat_q.start_message(rt.engine, session, "Maak een lijst")
    roles.set_role(rt.engine, OWN_AGENT, roles.OWN)
    tokens = set_connection(OWN_AGENT, scopes={"read", "coach.write"})
    given = {
        "text": "Staat klaar.",
        "in_reply_to": user["id"],
        "idempotency_key": chat_q.reply_key(user["id"]),
        "files": [{"name": "voorbeeld.txt", "text": "inhoud-a"}],
    }
    try:
        anyio.run(build_server(rt).call_tool, "vibesynergy_chat_reply", given)
    finally:
        reset_connection(tokens)
    with rt.engine.connect() as conn:
        log = json.dumps([r for r in conn.scalars(select(audit_log.c.detail))], default=str)
    assert "vibesynergy_chat_reply" in log or "in_reply_to" in log
    assert "inhoud-a" not in log and "voorbeeld.txt" not in log


def test_a_refused_public_text_does_not_name_the_file(rt):
    ident = _add(rt, LAB, "ferritin_result.txt")
    session = chat_q.main_session(rt.engine)["id"]
    chat_q.set_function(rt.engine, session, "texts", by=chat_q.BY_ATHLETE)
    model = FakeModel(said("Dat laat ik liggen."))
    send(rt, model, "Schrijf een tekst", files=[ident])
    assert "ferritin" not in json.dumps(model.requests[0]["messages"]).lower()


def test_photos_are_offered_for_the_model_that_answers(rt, monkeypatch):
    seen = []
    monkeypatch.setattr(catalog, "reads_images", lambda _rt, _p, model: seen.append(model) or True)
    monkeypatch.setattr(
        runner_settings, "choice", lambda _cfg, task: {"provider": "x", "model": task}
    )
    extra = chat_q.new_session(rt.engine, "Schema")["id"]
    chat_q.set_function(rt.engine, extra, "plan", by=chat_q.BY_ATHLETE)
    chat.reads_pictures(rt, chat_q.main_session(rt.engine)["id"])
    chat.reads_pictures(rt, extra)
    assert seen == [chat.TASK, chat.PLAN_TASK]
