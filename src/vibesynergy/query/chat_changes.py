"""What the AI coach changed in one chat answer, in a form the chat can show (#423).

The chat keeps one compact item per tool call (``coach_runner.chat.tool_item``). For a write
that item also carries ``what``: a language-neutral description of the thing that was
changed (its kind, name, date, a short text and the fields that changed from what to what,
or only to what where the old value is not known),
taken from the change log's own data (the stored race audit, the plan change's summary) or
from the call's arguments. ``group`` turns a message's items into the entries of its
"N changes made" list: several writes to the same thing in one answer become one entry that
shows the end result, a change waiting for the athlete stays apart, and an answer that
changed nothing has no entries at all. All wording is added by the page (i18n), never here.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window, utc_now
from vibesynergy.query import journal
from vibesynergy.store.schema import audit_log, plan_chat_change

log = logging.getLogger(__name__)

TEXT_WORDS = 8  # a note's "first words"
TEXT_CHARS = 60
VALUE_CHARS = 40
# The fields of a race or an event worth showing as "from, to" (short ones only).
RACE_FIELDS = (
    "name",
    "date",
    "end_date",
    "priority",
    "start_time",
    "sport",
    "location",
    "goal_time",
    "distance_m",
    "kind",
)

RACE_ACTIONS = {
    "vibesynergy_race_update": "change",
    "vibesynergy_race_set_priority": "change",
    "vibesynergy_event_workout": "change",
    "vibesynergy_race_delete": "remove",
    "vibesynergy_race_revert": "revert",
}
# What else the chat can write (#995): the kind and the action; the words are the page's.
SIMPLE = {
    "vibesynergy_limit_add": ("limit", "add"),
    "vibesynergy_limit_change": ("limit", "change"),
    "vibesynergy_limit_end": ("limit", "end"),
    "vibesynergy_limit_from_memory": ("limit", "add"),
    "vibesynergy_plan_settings_set": ("settings", "change"),
    "vibesynergy_plan_replan_apply": ("plan", "change"),
    "vibesynergy_plan_revision_revert": ("plan", "revert"),
    "vibesynergy_workout_rerender": ("plan", "change"),
    "vibesynergy_kb_note_add": ("knowledge", "add"),
    "vibesynergy_kb_note_edit": ("knowledge", "change"),
    "vibesynergy_kb_note_remove": ("knowledge", "remove"),
    "vibesynergy_change_comment": ("comment", "add"),
    "vibesynergy_revision_comment": ("comment", "add"),
    "vibesynergy_coach_log": ("comment", "add"),
    "vibesynergy_coach_retract": ("log", "remove"),
}


# What a write replaces for good, so the answer keeps what was there (``before``).
NOTE_FIELDS = {"text": "text", "tags": "tags", "date": "start_date", "end_date": "end_date"}
DAY = timedelta(days=1)  # without a date it is his own today, which may be a day off UTC
CHECKIN_FIELDS = ("sleep_quality", "soreness", "mood", "stress", "motivation", "note")


def before(engine: Engine, name: str, args: Any) -> dict[str, Any] | None:
    """The note or check-in as it is before a call that overwrites it; ``describe`` shows what
    was there, so nothing the athlete wrote is lost. Raises when it cannot be read."""
    if not isinstance(args, dict):
        return None
    if name == "vibesynergy_edit_note" and args.get("id"):
        try:
            return journal.get_note(engine, str(args["id"]))
        except ValueError:  # no such note: the tool says so
            return None
    if name == "vibesynergy_checkin":
        with contextlib.suppress(ValueError):  # not a date: the tool says so
            day = date.fromisoformat(str(args["date"])) if args.get("date") else None
            window = Window(day, day) if day else Window.last_days(3, utc_now().date() + DAY)
            return {str(c["date"]): c for c in journal.checkins(engine, window)}
    return None


def replaced(name: str, kept: list[dict[str, Any]]) -> dict[str, Any] | None:
    """``before``, from what the write itself found (``journal.keep_overwritten``)."""
    if not kept:
        return None
    if name == "vibesynergy_edit_note":
        return kept[0]
    if name == "vibesynergy_checkin":
        return {str(row["date"]): row for row in kept}
    return None


def _overwritten(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """The fields that differ, in full: this is the only place the old words are kept."""

    def shown(value: Any) -> Any:
        return ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else value

    return [
        {"field": field, "from": shown(old.get(field)), "to": shown(value)}
        for field, value in new.items()
        if shown(old.get(field)) != shown(value)
    ]


def first_words(text: Any) -> str | None:
    """The first words of a note or memory item, cut short."""
    words = str(text or "").split()
    if not words:
        return None
    cut = " ".join(words[:TEXT_WORDS])
    more = len(cut) > TEXT_CHARS or len(words) > TEXT_WORDS
    return cut[:TEXT_CHARS].rstrip() + ("…" if more else "")


def _short(value: Any) -> Any:
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = str(value)
    return text if len(text) <= VALUE_CHARS else text[:VALUE_CHARS].rstrip() + "…"


def _fields(before: dict[str, Any], after: dict[str, Any], names: tuple[str, ...]) -> list[dict]:
    out = []
    for field in names:
        if before.get(field) != after.get(field):
            out.append(
                {"field": field, "from": _short(before.get(field)), "to": _short(after.get(field))}
            )
    return out


def _race(engine: Engine | None, name: str, args: dict[str, Any], data: dict[str, Any]) -> dict:
    race: dict[str, Any] = data["race"] if isinstance(data.get("race"), dict) else {}
    ident = race.get("id") or args.get("race_id")
    detail: dict[str, Any] = {}
    if data.get("audit_id") and engine is not None:
        with engine.connect() as conn:
            found = conn.execute(
                select(audit_log.c.detail).where(audit_log.c.id == int(data["audit_id"]))
            ).scalar()
        detail = found if isinstance(found, dict) else {}
    before, after = detail.get("before"), detail.get("after")
    if RACE_ACTIONS.get(name) == "remove" and after:
        after, before = None, race or before  # one date of a repeating event: that date
    shown = after or before or race or args
    kind = shown.get("kind") or args.get("kind") or ("race" if "race" in name else "event")
    action = RACE_ACTIONS.get(name, "add")
    if name == "vibesynergy_race_revert" and before and not after:
        action = "remove"  # undoing an added race takes it away
    out: dict[str, Any] = {
        "kind": "race" if kind == "race" else "event",
        "action": action,
        "key": f"race:{ident}" if ident else None,
        "name": shown.get("name"),
        "date": shown.get("date"),
        "end_date": shown.get("end_date") if action == "add" else None,
    }
    if action in ("change", "revert") and isinstance(before, dict) and isinstance(after, dict):
        out["fields"] = _fields(before, after, RACE_FIELDS)
    return out


def _plan_change(engine: Engine, change_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_chat_change).where(plan_chat_change.c.id == change_id))
            .mappings()
            .first()
        )
    return dict(row) if row else {}


def _session(engine: Engine | None, name: str, args: dict[str, Any], data: dict[str, Any]) -> dict:
    row = _plan_change(engine, int(data["change_id"])) if data.get("change_id") and engine else {}
    summary = row.get("summary") or {}
    undo_args = (row.get("undo") or {}).get("arguments") or {}
    ident = args.get("session_id") or undo_args.get("session_id") or data.get("session_id")
    action = str(summary.get("action") or "change")
    if name == "vibesynergy_plan_session_skip":
        action = "put_back" if args.get("put_back") else "skip"
    day = summary.get("date") or args.get("date")
    fields = []
    if summary.get("from_date") and summary.get("from_date") != day:
        fields.append({"field": "date", "from": summary["from_date"], "to": day})
    return {
        "kind": "session",
        "action": action,
        "key": f"session:{ident}" if ident else None,
        "name": summary.get("name") or args.get("name") or None,
        "date": day if not fields else None,
        "sport": summary.get("sport") or args.get("sport"),
        "fields": fields,
    }


def _memory(engine: Engine | None, args: dict[str, Any], data: dict[str, Any]) -> dict:
    text = args.get("text")
    ident = data.get("item_id") or args.get("item_id")
    if not text and ident and engine is not None:
        try:
            from vibesynergy.query import coach

            active = (coach.state(engine, "context", subject_id=1).get("active") or {}).get(
                "payload"
            ) or {}
            found = next((r for r in active.get("constraints") or [] if r.get("id") == ident), {})
            text = found.get("text")
        except Exception:  # a description is never worth failing the answer for
            log.debug("memory item text not found", exc_info=True)
    return {
        "kind": "memory",
        "action": {"add": "add", "retire": "remove"}.get(str(args.get("action")), "change"),
        "key": f"memory:{ident}" if ident else None,
        "text": first_words(text),
    }


def activity(engine: Engine | None, activity_id: Any) -> dict[str, Any]:
    """A done activity as the thing a change was made to: its name and day, and the page
    where the change is seen and changed back (``link``)."""
    from vibesynergy.query import views
    from vibesynergy.store.schema import activity_unified

    out: dict[str, Any] = {"kind": "activity", "action": "change", "key": None}
    if engine is None or not activity_id:
        return out
    group = views.resolve_activity(engine, str(activity_id))
    with engine.connect() as conn:
        row = conn.execute(
            select(
                activity_unified.c.name, activity_unified.c.sport, activity_unified.c.local_date
            ).where(activity_unified.c.group_id == group)
        ).first()
    out |= {"key": f"activity:{group}", "link": f"#/activity/{group}"}
    if row is not None:
        out |= {"name": row.name, "sport": row.sport, "date": str(row.local_date)}
    return out


def _activity(engine: Engine | None, name: str, args: dict[str, Any]) -> dict[str, Any]:
    out = activity(engine, args.get("id"))
    if name == "vibesynergy_activity_set_purpose":
        out["fields"] = [{"field": "purpose", "to": args.get("purpose") or "auto"}]
    else:
        out["fields"] = [
            {"field": field, "to": args[field]}
            for field in ("rpe", "feel")
            if args.get(field) is not None
        ]
    return out


def _manual(args: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """A measurement or an activity saved from his own words, with the stored values."""
    kind = data.get("kind") or args.get("kind")
    out: dict[str, Any] = {
        "kind": "activity" if kind == "activity" else "measurement",
        "action": "add",
        "key": None,
        "date": data.get("date") or args.get("date"),
    }
    values: dict[str, Any] = {}
    if kind == "activity":
        out |= {"name": args.get("name"), "sport": args.get("sport")}
        far = args.get("distance_km")
        values = {"minutes": args.get("minutes"), "distance_m": far and float(far) * 1000}
    elif kind == "sizes":
        values = data.get("values") or {}
    elif kind == "blood_pressure":
        pressure = f"{data.get('systolic'):g}/{data.get('diastolic'):g}"
        values = {"blood_pressure": pressure, "pulse": args.get("pulse")}
    else:
        values = {"weight_kg": data.get("kg")}
    out["fields"] = [{"field": k, "to": v} for k, v in values.items() if v is not None]
    return out


def _limit(engine: Engine | None, args: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """A limit by its own words: the call's, the answer's or the stored ones."""
    found = data["limit"] if isinstance(data.get("limit"), dict) else data
    ident = args.get("limit_id") or found.get("id")
    text = args.get("text") or found.get("text")
    if not text and ident and engine is not None:
        from vibesynergy.store.schema import athlete_limit

        with engine.connect() as conn:
            text = conn.execute(
                select(athlete_limit.c.text).where(athlete_limit.c.id == ident)
            ).scalar()
    return {"key": f"limit:{ident}" if ident else None, "text": first_words(text)}


def _note(args: dict[str, Any], data: dict[str, Any], old: dict[str, Any] | None) -> dict[str, Any]:
    """An edited note, with what it said before."""
    now = {**{k: args[k] for k in ("text", "tags") if args.get(k) is not None}, **data}
    out: dict[str, Any] = {
        "kind": "note",
        "action": "change",
        "key": f"note:{args.get('id')}",
        "date": now.get("start_date") or args.get("date"),
        "text": first_words(now.get("text")),
    }
    if old:
        was = {field: old.get(column) for field, column in NOTE_FIELDS.items()}
        new = {field: now[column] for field, column in NOTE_FIELDS.items() if column in now}
        out["fields"] = _overwritten(was, new)
    return out


def _day_entry(
    name: str, args: dict[str, Any], data: dict[str, Any], old: dict[str, Any] | None
) -> dict[str, Any]:
    """A check-in, or his verdict on a night's measurement: one per day."""
    kind = "checkin" if name == "vibesynergy_checkin" else "night"
    inner = next((v for v in data.values() if isinstance(v, dict) and v.get("date")), {})
    day = data.get("date") or inner.get("date") or args.get("date")
    out: dict[str, Any] = {
        "kind": kind,
        "action": "change",
        "key": f"{kind}:{day or 'today'}",
        "date": str(day) if day else None,
    }
    if was := (old or {}).get(str(day)):
        asked = {k: args[k] for k in CHECKIN_FIELDS if args.get(k) is not None}
        out["fields"] = _overwritten(was, {k: data.get(k, v) for k, v in asked.items()})
    return out


def _simple(
    engine: Engine | None, name: str, args: dict[str, Any], data: dict[str, Any]
) -> dict[str, Any] | None:
    kind, action = SIMPLE[name]
    if name == "vibesynergy_limit_from_memory" and not args.get("apply"):
        return None
    out: dict[str, Any] = {"kind": kind, "action": action, "key": None}
    if kind == "limit":
        return {**out, **_limit(engine, args, data)}
    if kind == "settings":
        return {**out, "key": "settings"}
    if kind == "knowledge":
        note = args.get("note_id")
        return {
            **out,
            "key": f"knowledge:note:{note}" if note else None,
            "name": args.get("article"),
        }
    if kind == "comment":
        return {**out, "text": first_words(args.get("text"))}
    return out


def _route(engine: Engine | None, name: str, args: dict[str, Any], data: dict[str, Any]) -> dict:
    """A route by its name; that of a workout by the workout's name and day."""
    ident = data.get("route_id") or args.get("route_id")
    out: dict[str, Any] = {"kind": "route", "name": data.get("name")}
    if name == "vibesynergy_route_make":
        action = "add"
    elif name == "vibesynergy_route_change":
        action = "remove" if args.get("delete") else "put_back" if args.get("restore") else "change"
        if action == "change":
            out["fields"] = [
                {"field": "name", "from": data.get("name_before"), "to": data.get("name")}
            ]
    else:
        action, ident = "change", args.get("session_id")
        from vibesynergy.query import routes

        held = routes.holder(engine, str(ident)) if engine is not None else None
        out |= {"name": (held or {}).get("name"), "date": (held or {}).get("date")}
        out["date"] = out["date"] and str(out["date"])
    return {**out, "action": action, "key": f"route:{ident}" if ident else None}


def describe(
    engine: Engine | None,
    name: str,
    args: dict[str, Any] | None,
    data: dict[str, Any],
    old: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The description of one write (the ``what`` of a chat item), or None for a tool this
    does not know. Never raises: the answer matters more than its description."""
    args = args if isinstance(args, dict) else {}
    try:
        if name in RACE_ACTIONS or name in ("vibesynergy_race_add", "vibesynergy_event_add"):
            return _race(engine, name, args, data)
        if name.startswith("vibesynergy_plan_session_"):
            return _session(engine, name, args, data)
        if name == "vibesynergy_plan_week_set":
            week = args.get("week")
            return {"kind": "week", "action": "change", "key": f"week:{week}", "number": week}
        if name == "vibesynergy_plan_target_set":
            week = args.get("week")
            return {
                "kind": "week",
                "action": "change",
                "key": f"week:{week}",
                "number": week,
                "sport": args.get("sport"),
            }
        if name == "vibesynergy_coach_memory_write":
            return _memory(engine, args, data)
        if name in SIMPLE:
            return _simple(engine, name, args, data)
        if name in ("vibesynergy_checkin", "vibesynergy_sleep_check_set"):
            return _day_entry(name, args, data, old)
        if name == "vibesynergy_manual_add":
            return _manual(args, data)
        if name == "vibesynergy_edit_note":
            return _note(args, data, old)
        if name == "vibesynergy_add_note":
            return {
                "kind": "note",
                "action": "add",
                "key": None,
                "date": args.get("date"),
                "text": first_words(args.get("text")),
            }
        if name == "vibesynergy_log_injury":
            return {
                "kind": "injury",
                "action": "change" if args.get("injury_id") else "add",
                "key": f"injury:{args['injury_id']}" if args.get("injury_id") else None,
                "name": args.get("body_part") or args.get("title"),
            }
        if name == "vibesynergy_kb_propose_change":
            return {
                "kind": "knowledge",
                "action": "change",
                "key": f"knowledge:{args.get('kind')}:{args.get('target')}",
                "name": args.get("title") or args.get("target"),
            }
        if name in ("vibesynergy_activity_set_purpose", "vibesynergy_activity_set_effort"):
            return _activity(engine, name, args)
        if name == "vibesynergy_activity_publish":
            shown = activity(engine, args.get("id"))
            return {**shown, "action": "publish", "key": f"publish:{shown['key']}"}
        if name in (
            "vibesynergy_route_make",
            "vibesynergy_route_change",
            "vibesynergy_session_route_suggest",
        ):
            return _route(engine, name, args, data)
        if name == "vibesynergy_coach_threshold_propose":
            return {"kind": "zones", "action": "change", "key": "zones"}
    except Exception:  # see the docstring
        log.warning("could not describe %s", name, exc_info=True)
    return None


# --- grouping -----------------------------------------------------------------------------------

DETAIL_KEYS = ("name", "date", "end_date", "sport", "text", "number", "label")


def _newest_first(ids: Iterable[int | str]) -> list[int | str]:
    """Plan changes newest first; what was typed in by hand (a text id) stands on its own."""
    return sorted(ids, key=lambda i: (isinstance(i, int), i if isinstance(i, int) else 0))[::-1]


def _merge(entry: dict[str, Any], what: dict[str, Any]) -> None:
    """A later write to the same thing: the end result wins, a field's "from" stays the first."""
    for key in DETAIL_KEYS:
        if what.get(key) is not None:
            entry[key] = what[key]
    fields = {f["field"]: dict(f) for f in entry["fields"]}
    for f in what.get("fields") or []:
        old = fields.get(f["field"])
        fields[f["field"]] = {**f, "from": old["from"]} if old and "from" in old else dict(f)
    # A field without "from" (what it was is not known) is shown as its new value alone.
    entry["fields"] = [f for f in fields.values() if "from" not in f or f["from"] != f["to"]]
    later = what.get("action")
    gone = later in ("remove", "skip") or (later == "end" and entry["action"] != "add")
    back = later in ("revert", "put_back") and entry["action"] in ("remove", "skip", "end")
    if gone or back:
        entry["action"] = later


def group(tools: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The entries of "N changes made" for one answer's items, the changes that wait for the
    athlete, a count per kind, and whether one Undo can take back everything."""
    entries: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(tools or []):
        if not item.get("ok"):
            continue
        what = item.get("what") or {"kind": "other", "action": "change", "key": None}
        if item.get("waiting") or item.get("queued"):
            row = {"tool": item.get("tool"), "link": item.get("link"), "what": what}
            waiting.append({**row, "queued": True} if item.get("queued") else row)
            continue
        if not (item.get("write") or item.get("undo")):
            continue
        key = what.get("key") or f"item:{index}"
        entry = by_key.get(key)
        undo = item.get("undo") or {}
        change = undo.get("plan_chat_change") or undo.get("manual")
        link = (item.get("undo") or {}).get("link") or item.get("link")
        if entry is None:
            entry = {
                "kind": what.get("kind") or "other",
                "tool": item.get("tool"),
                "action": what.get("action") or "change",
                "fields": [],
                "writes": 0,
                "changes": [],
                "undone": [],
                "link": link,
                "page_undo": False,
            }
            by_key[key] = entry
            entries.append(entry)
        entry["writes"] += 1
        _merge(entry, what)
        entry["link"] = link or entry["link"]
        entry["page_undo"] = entry["page_undo"] or bool((item.get("undo") or {}).get("link"))
        entry["changes"].append(change)
        entry["undone"].append(bool(item.get("undone")))
    for entry in entries:
        ids = entry.pop("changes")
        flags = entry.pop("undone")
        if all(ids):
            left = [i for i, gone in zip(ids, flags, strict=True) if not gone]
            entry["undo"] = {"changes": _newest_first(left)}
            entry["undone"] = all(flags)
        else:
            entry["undo"] = None  # undone on its page, through the link
            entry["undone"] = False
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1
    open_ids = [e for e in entries if e["undo"] is not None and not e["undone"]]
    everything = (
        len(entries) > 1 and all(e["undo"] is not None for e in entries) and len(open_ids) > 1
    )
    return {
        "entries": entries,
        "waiting": waiting,
        "counts": counts,
        "total": len(entries),
        "undo_all": (
            _newest_first(i for e in open_ids for i in e["undo"]["changes"]) if everything else None
        ),
    }
