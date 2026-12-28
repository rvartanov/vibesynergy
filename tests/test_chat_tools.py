"""The chat's fixed core of tools and the lookup of the others (#913). The model is a scripted
fake; all data is synthetic."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from test_chat import enable, rt, said, seen, send  # noqa: F401
from test_coach_runner import FakeModel, tool_use

from vibesynergy.coach_runner import chat, chat_tools, functions
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log

PROMPTS = Path(__file__).resolve().parents[1] / "docs" / "coach-prompts"
MAX_CORE_CHARS = 51_500  # the tools of an ordinary message; it was 124,000 before #913


def box(rt, fn=None) -> ToolBox:  # noqa: F811
    scopes = COACH_SCOPES | set(chat.registry.BY_ID["chat"].scopes)
    return ToolBox(rt, scopes, only=chat.function_tools(fn), also=frozenset({chat.REFRESH}))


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


@pytest.mark.parametrize("name", ["activity_unpublish", "vibesynergy_sql", "chat_tool_call"])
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


# --- the chat can do what an AI app can over MCP -------------------------------------------------


def test_every_mcp_tool_is_reachable_in_the_chat_or_has_its_reason(rt):  # noqa: F811
    """A new MCP tool goes in ``chat.READ_TOOLS`` or ``WRITE_TOOLS``, comes with a function,
    or gets its reason in ``chat.NOT_IN_CHAT``. The first two are then really offered: in
    full, or on the list of the lookup."""
    from vibesynergy.mcp.server import build_server

    every = set(build_server(rt).vibesynergy_tool_scopes)
    by_function = set().union(*(fn.tools for fn in functions.FUNCTIONS.values()))
    reachable = chat.CHAT_TOOLS | by_function
    forgotten = every - reachable - set(chat.NOT_IN_CHAT)
    assert not forgotten, f"in the MCP server, not in the chat, no reason: {sorted(forgotten)}"
    assert not set(chat.NOT_IN_CHAT) - every, "a reason for a tool that is gone"
    assert not set(chat.NOT_IN_CHAT) & reachable
    assert all(len(why.split()) > 3 for why in chat.NOT_IN_CHAT.values())
    offered = {d["name"] for d in box(rt).definitions()}
    assert offered == chat.CHAT_TOOLS
    assert set(chat.WRITE_LINKS) <= chat.WRITE_TOOLS


def do(rt, tool, arguments, words="Doe het"):  # noqa: F811
    """One looked-up call in a turn of its own: the chat's item and the tool's data."""
    model = FakeModel(run_it(tool, arguments), said("Gedaan."))
    _, answer = send(rt, model, words, page=seen(rt))
    (item,) = answer["tools"]
    (text,) = results(model, 1)
    return item, (json.loads(text)["data"] if item["ok"] and not item.get("ask") else text)


def after_his_yes(rt, tool, arguments):  # noqa: F811
    """A call that waits for his typed yes: nothing on the request alone, done on the yes."""
    item, told = do(rt, tool, arguments, "Haal de wedstrijd weg")
    assert item["ask"]["params"]["name"] == "Example run" and "Not done yet" in told
    assert not item.get("write")
    return do(rt, tool, arguments, "Ja")


def test_the_chat_adds_and_ends_a_limit(rt):  # noqa: F811
    enable(rt)
    item, data = do(rt, "limit_add", {"text": "voorlopig niet springen"})
    assert item["ok"], data
    assert item["write"] and item["link"] and "waiting" not in item
    assert item["what"]["kind"] == "limit" and item["what"]["action"] == "add"
    assert item["what"]["text"] == "voorlopig niet springen"
    ident = data["id"]
    item, data = do(rt, "limit_end", {"limit_id": ident, "reason": "klaar"})
    assert item["ok"], data
    assert item["what"]["action"] == "end" and item["what"]["key"] == f"limit:{ident}"
    assert item["what"]["text"] == "voorlopig niet springen"


def test_the_chat_deletes_a_race_and_brings_it_back(rt):  # noqa: F811
    enable(rt)
    _, added = do(
        rt,
        "race_add",
        {"name": "Example run", "date": "2030-05-04", "sport": "run", "reason": "asked"},
    )
    ident = added["race"]["id"]
    item, gone = after_his_yes(rt, "race_delete", {"race_id": ident, "reason": "asked"})
    assert item["ok"], gone
    assert item["what"]["action"] == "remove" and item["what"]["name"] == "Example run"
    assert item["link"] == "#/planning/events" and item["undo"]
    item, back = do(rt, "race_revert", {"audit_id": gone["audit_id"], "reason": "asked"})
    assert item["ok"], back
    assert item["what"]["action"] == "revert"
    # Undoing an added race takes it away, and says so.
    item, data = after_his_yes(
        rt, "race_revert", {"audit_id": added["audit_id"], "reason": "asked"}
    )
    assert item["ok"], data
    assert item["what"]["action"] == "remove" and item["what"]["name"] == "Example run"


def test_a_yes_to_one_race_takes_no_other_away(rt):  # noqa: F811
    from vibesynergy.query import race_events

    enable(rt)
    ids = [
        race_events.add(
            rt.engine, {"name": name, "date": day, "sport": "run"}, reason="r", author="user"
        )["race"]["id"]
        for name, day in (("Example run", "2030-05-04"), ("Other run", "2030-06-01"))
    ]
    do(rt, "race_delete", {"race_id": ids[0], "reason": "asked"}, "Haal hem weg")
    item, _ = do(rt, "race_delete", {"race_id": ids[1], "reason": "asked"}, "Ja")
    assert item["ask"]["params"]["name"] == "Other run"
    item, told = do(rt, "race_delete", {"race_id": "none", "reason": "asked"}, "Ja")
    assert not item["ok"] and "none" in told
    assert all(race_events.get(rt.engine, i)["deleted_at"] is None for i in ids)


def test_what_a_note_or_check_in_said_stays_in_the_answer(rt):  # noqa: F811
    from vibesynergy.query import journal

    enable(rt)
    old = "Old words " * 60
    note = journal.add_note(rt.engine, start=date(2030, 3, 4), text=old, tags=["travel"])
    item, data = do(rt, "edit_note", {"id": note["id"], "text": "New"})
    assert item["ok"], data
    assert item["what"]["fields"] == [{"field": "text", "from": old.strip(), "to": "New"}]
    do(rt, "checkin", {"soreness": 2, "note": "First", "date": "2030-03-04"})
    item, _ = do(rt, "checkin", {"soreness": 4, "note": "Second", "date": "2030-03-04"})
    assert item["what"]["fields"] == [
        {"field": "soreness", "from": 2, "to": 4},
        {"field": "note", "from": "First", "to": "Second"},
    ]


def test_nothing_is_overwritten_when_the_old_words_cannot_be_read(rt, monkeypatch):  # noqa: F811
    from vibesynergy.query import chat_changes, journal

    enable(rt)
    note = journal.add_note(rt.engine, start=date(2030, 3, 4), text="Example")

    def broken(*_):
        raise RuntimeError("no database")

    monkeypatch.setattr(chat_changes, "before", broken)
    item, text = do(rt, "edit_note", {"id": note["id"], "text": "New"})
    assert not item["ok"] and "nothing was changed" in text
    assert journal.get_note(rt.engine, note["id"])["text"] == "Example"


def test_a_put_back_race_in_one_answer_is_not_shown_as_removed():
    from vibesynergy.query import chat_changes

    def item(action):
        return {
            "ok": True,
            "write": True,
            "what": {"kind": "race", "action": action, "key": "race:1", "name": "Example run"},
        }

    (entry,) = chat_changes.group([item("remove"), item("revert")])["entries"]
    assert entry["action"] == "revert"
    (entry,) = chat_changes.group([item("add"), item("remove")])["entries"]
    assert entry["action"] == "remove"


def test_what_wrote_nothing_is_no_change():
    def item(tool, data, args=None):
        text = data if isinstance(data, str) else json.dumps({"data": data})
        return chat.tool_item(f"vibesynergy_{tool}", text, False, args or {})

    for found in (
        item("plan_replan_apply", {"written": False, "changed": True}),
        item("plan_replan_apply", {"written": False, "replay": True}),
        item("workout_rerender", '{"data": {"changes": [ [cut', {"from_date": "2030-03-04"}),
    ):
        assert "write" not in found and "waiting" not in found
    done = item("workout_rerender", '{"data": {"changes": [ [cut', {"dry_run": False})
    assert done["write"] and done["what"]["kind"] == "plan"
    done = item("workout_rerender", {"dry_run": False, "results": []}, {"dry_run": "false"})
    assert done["write"]
    held = item("plan_replan_apply", {"written": False, "status": "proposed", "proposal_id": 1})
    assert held["waiting"]


@pytest.mark.parametrize(
    ("tool", "kind", "action"),
    [
        ("limit_change", "limit", "change"),
        ("plan_replan_apply", "plan", "change"),
        ("plan_revision_revert", "plan", "revert"),
        ("kb_note_add", "knowledge", "add"),
        ("kb_note_edit", "knowledge", "change"),
        ("kb_note_remove", "knowledge", "remove"),
        ("change_comment", "comment", "add"),
        ("revision_comment", "comment", "add"),
        ("coach_retract", "log", "remove"),
        ("sleep_check_set", "night", "change"),
        ("event_workout", "event", "change"),
    ],
)
def test_every_new_write_is_named_with_where_to_see_it(tool, kind, action):
    result = json.dumps({"data": {"date": "2030-03-04"}})
    found = chat.tool_item(f"vibesynergy_{tool}", result, False, {"text": "Example"})
    assert found["write"] and found["link"].startswith("#/")
    assert (found["what"]["kind"], found["what"]["action"]) == (kind, action)


def test_the_chat_saves_a_check_in_and_changes_a_note_but_deletes_none(rt):  # noqa: F811
    from vibesynergy.query import journal

    enable(rt)
    item, data = do(rt, "checkin", {"soreness": 2, "date": "2030-03-04"})
    assert item["ok"], data
    assert item["what"] == {
        "kind": "checkin",
        "action": "change",
        "key": "checkin:2030-03-04",
        "date": "2030-03-04",
    }
    note = journal.add_note(rt.engine, start=date(2030, 3, 4), text="Example note")
    item, data = do(rt, "edit_note", {"id": note["id"], "text": "Another example"})
    assert item["ok"], data
    assert journal.get_note(rt.engine, note["id"])["text"] == "Another example"
    item, text = do(rt, "edit_note", {"id": note["id"], "delete": True})
    assert not item["ok"] and "#/diary" in text
    assert journal.get_note(rt.engine, note["id"])


def test_the_chat_changes_a_plan_setting_he_asks_for(rt):  # noqa: F811
    from vibesynergy.query import plan_builder

    enable(rt)
    item, data = do(rt, "plan_settings_set", {"hours_max": 9, "reason": "asked"})
    assert item["ok"], data
    assert "waiting" not in item and item["what"]["kind"] == "settings"
    assert plan_builder.chosen_settings(rt.settings.data_dir)["hours_max"] == 9


def test_fetching_new_data_is_no_change(rt):  # noqa: F811
    enable(rt)
    item, data = do(rt, "refresh", {})
    assert item["ok"] and "queued" in data
    assert "write" not in item and "what" not in item


# --- what a message costs ------------------------------------------------------------------------


def test_what_every_answer_repeats_is_given_once(rt):  # noqa: F811
    from vibesynergy.coach_runner.tools import REPEATED_META

    enable(rt)
    model = FakeModel(
        tool_use("vibesynergy_races", {}, 1), tool_use("vibesynergy_notes", {}, 2), said("Hoi.")
    )
    send(rt, model, "Hoi")
    first, second = (json.loads(results(model, n)[0])["meta"] for n in (1, 2))
    assert first.keys() >= {"timezone", "warnings"}
    assert "warnings" in second and not REPEATED_META & second.keys()


def test_meta_that_was_cut_away_is_given_again(rt):  # noqa: F811
    box = ToolBox(rt, COACH_SCOPES, meta_once=True, max_result_chars=1000)
    text, _ = box.call("vibesynergy_catalog", {})
    assert "[cut:" in text and '"timezone"' not in text
    asked = ("vibesynergy_notes", {"period": "last_7d"})
    assert '"timezone"' in box.call(*asked)[0]
    assert '"timezone"' not in box.call(*asked)[0]
    box.forget_meta()
    assert '"timezone"' in box.call(*asked)[0]


def test_the_chat_is_not_sent_to_the_handbook(rt):  # noqa: F811
    from vibesynergy.mcp.server import GUIDE

    enable(rt)
    model = FakeModel(said("Hoi."))
    send(rt, model, "Hoi")
    text = model.requests[0]["system"][0]["text"]
    assert "Call" not in text.split("\n\n")[0] and GUIDE.split("\n\n", 1)[1] in text


@pytest.mark.parametrize("job", ["chat", "insight", "morning"])
def test_a_change_of_model_keeps_the_measured_rhythm(rt, job):  # noqa: F811
    """The 1-hour cache costs more to write. A chat that is mostly quiet for hours keeps the
    5-minute one, also on the first messages on another model; the summary, which runs right
    after an answer without the shared start, is no message."""
    from vibesynergy.coach_runner import caching
    from vibesynergy.coach_runner import settings as runner_settings
    from vibesynergy.store.schema import coach_run

    now = datetime(2030, 3, 4, 8, 30, tzinfo=UTC)
    rows = []
    for n in range(8):
        at = now - timedelta(hours=5 * (n + 1))
        rows.append((f"run-{n}", at))
        if job == "chat":
            rows.append((f"summary-1-{n}", at + timedelta(minutes=10)))
    with rt.engine.begin() as conn:
        for key, at in rows:
            conn.execute(
                coach_run.insert().values(
                    job=job,
                    run_key=key,
                    for_date=at.date(),
                    trigger="chat",
                    status="done",
                    attempts=1,
                    model="claude-haiku-5-5",
                    started_at=at,
                    updated_at=at,
                    turns=1,
                    input_tokens=0,
                    output_tokens=0,
                    cache_write_tokens=0,
                    cache_read_tokens=0,
                    cost_usd=0.0,
                )
            )
    cfg = runner_settings.load(rt)
    for model in ("claude-haiku-5-5", "claude-opus-5-6"):
        found = caching.choose_ttl(rt, cfg, job, model, now)
        assert found["prefix"] == found["job"] == "5m", found


def test_a_listed_tool_named_after_the_chat_is_found_by_its_short_name():
    listed = {n.removeprefix(chat_tools.PREFIX) for n in chat.CHAT_TOOLS}
    assert {n for n in listed if n.startswith("chat_")} == chat_tools.CHAT_NAMED
    assert chat_tools.full_name("chat_file") == "vibesynergy_chat_file"
    assert chat_tools.full_name(chat.FUNCTION_START) == chat.FUNCTION_START


def test_a_change_that_waits_for_a_running_revision_is_not_done_yet():
    from vibesynergy.query import chat_changes

    data = {"written": False, "queued_behind_revision": True}
    for tool in ("plan_session_move", "workout_rerender"):
        text = json.dumps({"data": {**data, "dry_run": False}})
        item = chat.tool_item(f"vibesynergy_{tool}", text, False, {"dry_run": False})
        assert item["queued"] and "waiting" not in item
        found = chat_changes.group([item])
        assert not found["entries"] and [w["queued"] for w in found["waiting"]] == [True]


def test_a_rerender_that_every_day_refused_changed_nothing():
    data = {"dry_run": False, "written": False, "count": 0, "results": [{"refused": "no"}]}
    item = chat.tool_item(
        "vibesynergy_workout_rerender", json.dumps({"data": data}), False, {"dry_run": False}
    )
    assert "write" not in item and "waiting" not in item


def test_the_words_replaced_are_the_ones_that_stood_there(rt, monkeypatch):  # noqa: F811
    """He changes his note while the AI coach works: what it then replaces is his new text."""
    from vibesynergy.query import chat_changes, journal

    enable(rt)
    note = journal.add_note(rt.engine, start=date(2030, 3, 4), text="First")
    before = chat_changes.before

    def then_he_writes(engine, name, args):
        found = before(engine, name, args)
        if name == "vibesynergy_edit_note":
            journal.edit_note(engine, note["id"], text="His own")
        return found

    monkeypatch.setattr(chat_changes, "before", then_he_writes)
    item, _ = do(rt, "edit_note", {"id": note["id"], "text": "New"})
    assert item["what"]["fields"] == [{"field": "text", "from": "His own", "to": "New"}]


def test_one_date_of_a_repeating_event_taken_out_shows_that_date(rt):  # noqa: F811
    from vibesynergy.query import chat_changes

    series = {"name": "Example club run", "date": "2030-03-04", "kind": "event"}
    with rt.engine.begin() as conn:
        ident = conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="user",
                action="race.delete",
                detail={"before": series, "after": {**series, "skipped": ["2030-03-18"]}},
            )
        ).inserted_primary_key[0]
    what = chat_changes._race(
        rt.engine,
        "vibesynergy_race_delete",
        {"race_id": "race-a"},
        {"audit_id": ident, "race": {**series, "id": "race-a", "date": "2030-03-18"}},
    )
    assert (what["action"], what["date"]) == ("remove", "2030-03-18")
