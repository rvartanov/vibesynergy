"""What the AI coach changed in one chat answer (#423): the description of each write from the
change log's own data, and the grouping into the entries of "N changes made". Synthetic data
only; dates are fixed."""

from __future__ import annotations

import json

from vibesynergy.query import chat_changes, race_events


def race_item(engine, *, ident, name, audit_id, tool="vibesynergy_race_update", args=None):
    data = {"race": {"id": ident, "name": name, "date": "2030-04-06"}, "audit_id": audit_id}
    what = chat_changes.describe(engine, tool, args or {"race_id": ident}, data)
    return {
        "tool": tool,
        "ok": True,
        "write": True,
        "undo": {"link": "#/planning/events"},
        "link": "#/planning/events",
        "what": what,
    }


def test_four_writes_to_the_same_event_are_one_entry_with_the_end_result(runtime):
    engine = runtime.engine
    added = race_events.add(
        engine,
        {"kind": "group_training", "name": "Club session", "date": "2030-04-02"},
        reason="Asked for",
        author="test",
    )
    ident = added["race"]["id"]
    items = []
    for day, place in (("2030-04-03", None), ("2030-04-04", "Test park"), ("2030-04-05", None)):
        values = {"date": day, **({"location": place} if place else {})}
        out = race_events.change(engine, ident, values, reason="Asked for", author="test")
        items.append(race_item(engine, ident=ident, name="Club session", audit_id=out["audit_id"]))
    final = race_events.change(engine, ident, {"date": "2030-04-06"}, reason="x", author="test")
    items.append(race_item(engine, ident=ident, name="Club session", audit_id=final["audit_id"]))

    grouped = chat_changes.group(items)

    assert grouped["total"] == 1
    entry = grouped["entries"][0]
    assert entry["writes"] == 4
    assert entry["kind"] == "event" and entry["name"] == "Club session"
    assert entry["date"] == "2030-04-06"
    # from the first state of the answer to the last, not four steps in between
    by_field = {f["field"]: f for f in entry["fields"]}
    assert by_field["date"] == {"field": "date", "from": "2030-04-02", "to": "2030-04-06"}
    assert by_field["location"]["from"] is None and by_field["location"]["to"] == "Test park"
    assert grouped["counts"] == {"event": 1}
    assert entry["link"] == "#/planning/events" and entry["page_undo"] is True
    json.dumps(grouped)  # it is stored and sent as JSON


def test_a_write_that_ends_where_it_began_shows_no_field_change(runtime):
    engine = runtime.engine
    added = race_events.add(
        engine, {"kind": "camp", "name": "Camp", "date": "2030-05-01"}, reason="x", author="t"
    )
    ident = added["race"]["id"]
    items = []
    for day in ("2030-05-02", "2030-05-01"):
        out = race_events.change(engine, ident, {"date": day}, reason="x", author="t")
        items.append(race_item(engine, ident=ident, name="Camp", audit_id=out["audit_id"]))
    entry = chat_changes.group(items)["entries"][0]
    assert entry["fields"] == []


def test_mixed_kinds_count_per_kind_and_a_note_keeps_its_first_words():
    memory = chat_changes.describe(
        None,
        "vibesynergy_coach_memory_write",
        {
            "action": "add",
            "text": "Prefers the long run on Thursdays because the weekend is for the family trip",
        },
        {"item_id": "coach-1"},
    )
    assert memory["text"] == "Prefers the long run on Thursdays because the…"
    note = chat_changes.describe(
        None, "vibesynergy_add_note", {"text": "Felt strong", "date": "2030-03-04"}, {}
    )
    week = chat_changes.describe(None, "vibesynergy_plan_week_set", {"week": 7, "hours": {}}, {})
    tools = [
        {"tool": "vibesynergy_coach_memory_write", "ok": True, "write": True, "what": memory},
        {
            "tool": "vibesynergy_add_note",
            "ok": True,
            "write": True,
            "undo": {"link": "#/diary"},
            "link": "#/diary",
            "what": note,
        },
        {
            "tool": "vibesynergy_plan_week_set",
            "ok": True,
            "write": True,
            "undo": {"plan_chat_change": 11},
            "what": week,
        },
        {
            "tool": "vibesynergy_plan_week_set",
            "ok": True,
            "write": True,
            "undo": {"plan_chat_change": 12},
            "what": week,
        },
    ]
    grouped = chat_changes.group(tools)
    assert grouped["total"] == 3
    assert grouped["counts"] == {"memory": 1, "note": 1, "week": 1}
    week_entry = grouped["entries"][2]
    assert week_entry["undo"] == {"changes": [12, 11]}  # newest first: back to before the answer
    # one of the changes can only be undone on its page, so there is no "undo everything"
    assert grouped["undo_all"] is None


def test_undo_everything_only_when_every_change_can_be_undone_here():
    def plan(number, change):
        return {
            "tool": "vibesynergy_plan_session_move",
            "ok": True,
            "write": True,
            "undo": {"plan_chat_change": change},
            "what": {"kind": "session", "action": "move", "key": f"session:{number}"},
        }

    grouped = chat_changes.group([plan(1, 5), plan(2, 6)])
    assert grouped["undo_all"] == [6, 5]
    # after one was undone, the rest can still be undone together only when there are several
    undone = [{**plan(1, 5), "undone": True}, plan(2, 6)]
    assert chat_changes.group(undone)["undo_all"] is None
    assert chat_changes.group(undone)["entries"][0]["undone"] is True


def test_nothing_changed_gives_no_entries_and_a_waiting_change_stays_apart():
    reads = [
        {"tool": "vibesynergy_today", "ok": True},
        {"tool": "vibesynergy_race_add", "ok": False},
    ]
    empty = chat_changes.group(reads)
    assert empty["total"] == 0 and empty["entries"] == [] and empty["waiting"] == []
    assert chat_changes.group(None)["total"] == 0
    waiting = chat_changes.describe(
        None,
        "vibesynergy_race_add",
        {"name": "Spring 10k", "date": "2030-04-06", "sport": "run"},
        {},
    )
    held = {
        "tool": "vibesynergy_race_add",
        "ok": True,
        "write": True,
        "waiting": True,
        "link": "#/inbox",
        "what": waiting,
    }
    grouped = chat_changes.group([held])
    assert grouped["total"] == 0
    assert grouped["waiting"][0]["what"]["name"] == "Spring 10k"
    assert grouped["waiting"][0]["link"] == "#/inbox"


def test_typed_values_are_undone_with_the_plan_changes_of_the_answer():
    tools = [
        {"tool": "t", "ok": True, "write": True, "undo": undo}
        for undo in ({"plan_chat_change": 5}, {"manual": "manual-a"}, {"plan_chat_change": 6})
    ]
    assert chat_changes.group(tools)["undo_all"] == [6, 5, "manual-a"]
