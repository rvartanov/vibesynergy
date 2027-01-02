"""The athlete's own plan changes: preview, carry out or keep as a draft (#245).

A change to the plan builder settings reshapes the season plan. In the portal the athlete
first sees what it would change, then chooses:

- **Doorvoeren** (``commit``): the change is saved and the season engine runs at once from
  the first affected week (``plan_builder.apply``): one plan revision with its notice,
  undo and comments, as every revision. The replan task is queued straight away, without
  the quiet wait, so the AI coach fine-tunes that same revision (``replan.queue_now``).
- **Opslaan als concept** (``save_draft``): the change is stored in ``plan_draft`` and
  changes nothing. The replan fingerprint, the plan, the mirrors, Garmin and the calendar
  feeds never read drafts. One draft per subject (the builder settings, or one race or
  event); several drafts can be carried out together.
- **Annuleren**: nothing happens.

The **preview** (``preview``) is a dry run of the same engine: the pending edit is applied
in memory only (``plan_builder.pending``, ``races.pending``) and ``plan_builder.apply``
runs with ``dry_run``, so nothing is written anywhere. It shows per week phase, kind and
hours before and after, the sessions added, moved, changed or taken out, the taper and
recovery around the races, and the flags as warnings.

A change the athlete asks the AI coach for (MCP, a comment on a revision, later the chat)
skips the preview: it goes through ``follow``, the same path as Doorvoeren, with his words
quoted in the reason. Automatic triggers (an injury, a missed week, a comment) stay with
the replan task as before.

A race or event edit (#424) never reshapes the plan: it saves directly with undo, and the
portal offers to let the AI coach revise only the weeks around it (``race_weeks``).

An edit is one of:

- ``{"subject": "settings", "settings": {...}}``: builder settings, merged over the stored
  ones (top-level keys; checked by ``plan_builder.validate``);
- ``{"subject": "race", "action": "add", "values": {...}}``;
- ``{"subject": "race", "action": "change", "id": "...", "values": {...}}``;
- ``{"subject": "race", "action": "delete", "id": "..."}``.

``values`` are the race form's fields (``race_events.validate``).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, delete, insert, select, update

from vibesynergy.core.timeutil import user_today, utc_now
from vibesynergy.store.schema import plan_draft

SETTINGS = "settings"
RACE = "race"
ACTIONS = ("add", "change", "delete")
# The race fields the season engine reads; a change to another field (the name, a note,
# the start time) does not reshape the plan, so it needs no preview (#245).
PLAN_FIELDS = (
    "date",
    "end_date",
    "priority",
    "distance_m",
    "distance_km",
    "sport",
    "kind",
    "repeat",
    "duration_min",
    "session",
)
# How many weeks with session changes list them one by one in the preview (presentation).
LIST_WEEKS = 4
# The weeks shown around a race for its taper and recovery: before the race week and after.
RACE_WEEKS_BEFORE, RACE_WEEKS_AFTER = 4, 1
MAX_DRAFTS = 50
MAX_EDITS = 20
REQUEST_LIMIT = 1000


WHEN = ("after", "interrupt")  # a change while a revision runs (#267)


class RevisionRunning(Exception):
    """Doorvoeren while a revision runs (#267): nothing was saved; the athlete chooses
    (``when``): wait and carry it out after, interrupt and carry it out now, or keep it as a
    draft. ``running``: the running revision's progress."""

    def __init__(self, running: dict[str, Any]) -> None:
        super().__init__("A plan revision is running")
        self.running = running


class ChangeError(ValueError):
    """An edit that cannot be previewed or carried out, with a message that says why.
    ``code`` and ``values`` carry a race error's details for the page."""

    def __init__(
        self, message: str, code: str | None = None, values: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.values = values or {}


# --- edits -------------------------------------------------------------------------------------


def _race_error(exc: Exception) -> ChangeError:
    return ChangeError(str(exc), getattr(exc, "code", None), getattr(exc, "values", None))


def subject_of(edit: dict[str, Any]) -> str:
    """The draft subject of an edit: one draft per subject."""
    if edit["subject"] == SETTINGS:
        return SETTINGS
    if edit["action"] == "add":
        return f"race:new:{edit['key']}"
    return f"race:{edit['id']}"


def check(engine: Engine, edit: Any) -> dict[str, Any]:
    """One edit, checked as the save would check it; raises ``ChangeError``."""
    from vibesynergy.query import plan_builder, race_events

    if not isinstance(edit, dict):
        raise ChangeError("an edit is an object with its subject")
    subject = edit.get("subject")
    if subject == SETTINGS:
        try:
            settings = plan_builder.validate(edit.get("settings") or {}, removals=True)
        except (TypeError, ValueError) as exc:
            raise ChangeError(str(exc)) from exc
        if not settings:
            raise ChangeError("settings: give at least one setting")
        return {"subject": SETTINGS, "settings": settings}
    if subject != RACE:
        raise ChangeError("subject must be settings or race")
    action = edit.get("action")
    if action not in ACTIONS:
        raise ChangeError(f"action must be one of {', '.join(ACTIONS)}")
    values = edit.get("values") or {}
    if not isinstance(values, dict):
        raise ChangeError("values is an object with the race fields")
    values = {k: v for k, v in values.items() if k in race_events.FIELDS or k == "distance_km"}
    if action == "add":
        try:
            race_events.validate(values)
        except race_events.RaceError as exc:
            raise _race_error(exc) from exc
        key = str(edit.get("key") or secrets.token_hex(4))[:40]
        return {"subject": RACE, "action": "add", "values": values, "key": key}
    ident = str(edit.get("id") or "")
    current = race_events.get(engine, ident) if ident else None
    if current is None or current.get("deleted_at") is not None:
        raise ChangeError(f"there is no race or event {ident!r}")
    # One date of a repeating event (#424): which dates the edit is for.
    scope = edit.get("scope") if current.get("series_id") else None
    if current.get("series_id") and scope not in race_events.SCOPES:
        raise ChangeError("this is one date of a repeating event: scope is one, following or all")
    extra = {"scope": scope} if scope else {}
    if action == "delete":
        return {"subject": RACE, "action": "delete", "id": ident, **extra}
    try:
        if scope:
            race_events.pending_rows(engine, ident, values, scope)
        else:
            race_events.validate(values, current)
    except race_events.RaceError as exc:
        raise _race_error(exc) from exc
    return {"subject": RACE, "action": "change", "id": ident, "values": values, **extra}


def check_all(engine: Engine, edits: Any) -> list[dict[str, Any]]:
    """Several edits, one per subject, settings first."""
    if not isinstance(edits, list) or not edits:
        raise ChangeError("give at least one edit")
    if len(edits) > MAX_EDITS:
        raise ChangeError(f"at most {MAX_EDITS} edits at once")
    out = [check(engine, e) for e in edits]
    subjects = [subject_of(e) for e in out]
    if len(set(subjects)) != len(subjects):
        raise ChangeError("one edit per setting group, race or event")
    return sorted(out, key=lambda e: e["subject"] != SETTINGS)


def event_edit(engine: Engine, edit: dict[str, Any]) -> bool:
    """An edit of a race or an event (#424): it never changes the plan. It saves directly
    with undo; the AI coach adjusts the weeks around it when the athlete asks (the owner's
    rule of 07-12-2026, for races too since #424 part 2: the generator no longer rebuilds
    an AI-built plan from the first affected week). Only the plan builder ("Make my plan")
    builds whole plans, when the athlete asks for one."""
    return edit["subject"] == RACE


def race_weeks(engine: Engine, data_dir: Any, row: dict[str, Any]) -> dict[str, Any] | None:
    """The weeks a race touches (#424 part 2), for the AI coach's request after a race is
    saved: the taper before it and the recovery after it, from the KB. ``first`` (a Monday)
    to ``last`` (a Sunday), with ``taper_weeks`` and ``recovery_weeks`` before and after the
    race week, and ``easy_days_before`` and ``recovery_days`` around a B or C race. An A
    race tapers the weeks chosen in the plan builder (else the season method's), and
    recovers ``[races.A] recovery_weeks``; a B or C race takes ``[races.<P>]``. A value the
    KB lacks counts as none. None for an event."""
    from vibesynergy.query import plan_builder, season_method

    if (row.get("kind") or RACE) != RACE or not row.get("date"):
        return None
    day = row["date"] if isinstance(row["date"], date) else date.fromisoformat(str(row["date"]))
    priority = row.get("priority")
    kb = season_method.load(engine)

    def number(*path: str) -> int:
        found = season_method.number(kb, "races", *path)
        return int(found) if found is not None and found >= 0 else 0

    taper = recovery = before = after = 0
    if priority == "A":
        chosen = plan_builder.chosen_settings(data_dir).get("taper_weeks")
        taper = int(chosen) if isinstance(chosen, int) else number("A", "taper_weeks")
        recovery = number("A", "recovery_weeks")
    elif priority in ("B", "C"):
        taper = number(priority, "taper_weeks")
        before = number(priority, "easy_days_before")
        lacking: set[str] = set()
        after = max(
            number(priority, "easy_days_after"),
            plan_builder.recovery_days({**row, "priority": priority}, kb, lacking) or 0,
        )
    monday = day - timedelta(days=day.weekday())
    first = min(monday - timedelta(weeks=taper), day - timedelta(days=before))
    last = max(monday + timedelta(days=6, weeks=recovery), day + timedelta(days=after))
    first -= timedelta(days=first.weekday())
    last += timedelta(days=6 - last.weekday())
    return {
        "first": first.isoformat(),
        "last": last.isoformat(),
        "taper_weeks": taper,
        "recovery_weeks": recovery,
        "easy_days_before": before,
        "recovery_days": after,
    }


def reshapes(engine: Engine, edit: dict[str, Any]) -> bool:
    """Whether an edit can change the season plan (else it saves without a preview). A race
    or an event never does (#424)."""
    from vibesynergy.query import race_events

    if event_edit(engine, edit):
        return False
    if edit["subject"] == SETTINGS or edit["action"] in ("add", "delete"):
        return True
    if edit.get("scope") in ("following", "all"):
        return True  # more dates of a repeating event
    current = race_events.get(engine, edit["id"]) or {}
    values = {**edit["values"], "repeat": None} if edit.get("scope") else edit["values"]
    row = race_events.validate(values, current)
    return any(row.get(k) != current.get(k) for k in PLAN_FIELDS if k in row)


def title_of(engine: Engine, edit: dict[str, Any]) -> str:
    """What the edit is about, for a list: the race or event's name, or "" for settings."""
    from vibesynergy.query import race_events

    if edit["subject"] == SETTINGS:
        return ""
    if edit["action"] == "add":
        return str(edit["values"].get("name") or "")[:200]
    found = race_events.get(engine, edit["id"]) or {}
    name = edit.get("values", {}).get("name") or found.get("name") or edit["id"]
    return str(name)[:200]


# --- the dry run ---------------------------------------------------------------------------------


def _pending(engine: Engine, data_dir: Any, edits: list[dict[str, Any]]):
    """The builder settings and race rows as they would be after ``edits`` (in memory)."""
    from vibesynergy.query import plan_builder, race_events

    chosen: dict[str, Any] | None = None
    rows: list[dict[str, Any]] = []
    for i, edit in enumerate(edits):
        if edit["subject"] == SETTINGS:
            chosen = plan_builder.merge_settings(
                chosen or plan_builder.chosen_settings(data_dir), edit["settings"]
            )
            continue
        if edit.get("scope"):  # a date of a repeating event (#424)
            values = None if edit["action"] == "delete" else edit["values"]
            rows += race_events.pending_rows(engine, edit["id"], values, edit["scope"])
            continue
        if edit["action"] == "delete":
            rows.append({"id": edit["id"], "row": None})
            continue
        current = race_events.get(engine, edit["id"]) if edit["action"] == "change" else None
        row = race_events.validate(edit["values"], current)
        ident = edit["id"] if current else f"~pending-{i}-{edit['key']}"
        base = current or {"links": {}, "origin": "vibesynergy", "deleted_at": None}
        rows.append({"id": ident, "row": {**base, **row, "deleted_at": None}})
    return chosen, rows


def check_choices(engine: Engine, data_dir: Any, today: date, edits: list[dict[str, Any]]) -> None:
    """Refuse settings whose main race, sport and method do not fit each other (#339),
    after the edits (checked); raises ``ChangeError``. Only when an edit sets one of them."""
    from vibesynergy.query import plan_builder, races

    change: dict[str, Any] = {}
    for edit in edits:
        if edit["subject"] == SETTINGS:
            change.update(edit["settings"])
    if not any(k in change for k in plan_builder.CHAIN):
        return
    chosen, rows = _pending(engine, data_dir, edits)
    with races.pending(rows):
        found = plan_builder.goal_races(engine, today)
        current = {**plan_builder.defaults(engine, today), **(chosen or {})}
    try:
        plan_builder.check_choices(engine, current, found, change)
    except ValueError as exc:
        raise ChangeError(str(exc)) from exc


def _info(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    day = row["date"]
    return {
        "date": day.isoformat() if isinstance(day, date) else str(day),
        "priority": row.get("priority"),
        "kind": row.get("kind") or RACE,
    }


def race_state(engine: Engine, ident: str) -> dict[str, Any] | None:
    """A race or event as the first affected week reads it (``{"date", "priority",
    "kind"}``), or None when there is none."""
    from vibesynergy.query import race_events

    return _info(race_events.get(engine, ident))


def next_monday(today: date) -> date:
    return today + timedelta(days=(7 - today.weekday()) % 7 or 7)


def first_day(
    engine: Engine,
    today: date,
    *,
    settings: bool,
    states: list[dict[str, Any]],
    last: date | None,
) -> date:
    """The first day the builder rebuilds from (the replan's rule, #229 phase 3).

    - A settings change, or a race that anchors the season (an A race, or the last race,
      before or after the change): from next Monday.
    - A B or C race, or an event: from the Monday of the week of its earliest date (old or
      new), minus the easy days before it that the KB season method gives that priority.

    ``states``: each changed race or event before and after (``{"date", "priority",
    "kind"}``); ``last``: the last race's date as it is now."""
    from vibesynergy.query import season_method

    start = next_monday(today)
    if settings:
        return start
    kb = season_method.load(engine)
    days: list[date] = []
    for info in states:
        day = date.fromisoformat(info["date"])
        anchor = info["kind"] == RACE and (
            info.get("priority") == "A" or last is None or day >= last
        )
        if anchor:
            return start
        reach = 0
        if info["kind"] == RACE and info.get("priority") in ("B", "C"):
            found = season_method.number(kb, "races", info["priority"], "easy_days_before")
            reach = int(found or 0)
        first = day - timedelta(days=reach)
        days.append(first - timedelta(days=first.weekday()))
    if not days:
        return start
    return max(min(days), today + timedelta(days=1))


def window_end(
    engine: Engine,
    *,
    settings: bool,
    states: list[dict[str, Any]],
    last: date | None,
) -> date | None:
    """The last day of the change window (#807), the pair of ``first_day``: for a B or C race
    that does not anchor the season, the Sunday of the week of its latest date (old or new)
    plus the easy days after it that the KB season method gives that priority. None where
    the whole season rebuilds (settings, an anchoring race) or there is no race change. The
    builder leaves every later session as stored."""
    from vibesynergy.query import season_method

    if settings or not states:
        return None
    kb = season_method.load(engine)
    ends: list[date] = []
    for info in states:
        day = date.fromisoformat(info["date"])
        if info["kind"] != RACE or info.get("priority") not in ("B", "C"):
            return None
        if info.get("priority") == "A" or last is None or day >= last:
            return None
        reach = int(season_method.number(kb, "races", info["priority"], "easy_days_after") or 0)
        end = day + timedelta(days=reach)
        ends.append(end + timedelta(days=6 - end.weekday()))
    return max(ends)


def _last_race(engine: Engine, today: date) -> date | None:
    from vibesynergy.query import races

    found = [r["date"] for r in races.rows(engine, today)]
    return max(found, default=None)


def _states(engine: Engine, edits: list[dict[str, Any]], rows: list[dict[str, Any]]):
    """Each changed race or event before (stored) and after (pending)."""
    from vibesynergy.query import race_events

    out = []
    for edit in edits:
        if edit["subject"] != RACE:
            continue
        if edit["action"] != "add":
            found = _info(race_events.get(engine, edit["id"]))
            if found:
                out.append(found)
    for item in rows:
        found = _info(item["row"])
        if found:
            out.append(found)
    return out


def _week_hours(state: dict[str, Any] | None) -> float | None:
    hours = (state or {}).get("hours")
    if not isinstance(hours, dict) or not hours:
        return None
    return round(sum(float(v or 0) for v in hours.values()), 2)


def _pair_moves(item: dict[str, Any]) -> dict[str, Any]:
    """A session taken out and the same session added on another day of that week is a
    move to the athlete (a session's id carries its day, so the revision has both)."""
    added = list(item["added"])
    removed = []
    moved = list(item["moved"])
    for gone in item["removed"]:
        twin = next((a for a in added if a.get("name") == gone.get("name")), None)
        if twin is None:
            removed.append(gone)
            continue
        added.remove(twin)
        moved.append({**twin, "from": gone["date"]})
    return {**item, "added": added, "removed": removed, "moved": moved}


def _week_line(
    item: dict[str, Any], drawn: tuple[dict[str, Any], dict[str, Any]] | None, *, sessions: bool
) -> dict[str, Any]:
    """One week of the preview's list. ``drawn``: the week before and after as the season chart
    counts it, core and mobility included; the list has those hours. A week of which only the
    workouts change is said too when that changes its hours."""
    was, now = drawn or (None, None)
    alone = not item["before"] and not item["after"]
    if alone and was and now and was["hours"] != now["hours"]:
        item = {**item, "before": was, "after": now}

    def side(state: dict[str, Any] | None, seen: dict[str, Any] | None) -> dict[str, Any] | None:
        if not state:
            return None
        hours = seen["hours"] if seen else _week_hours(state)
        return {"phase": state.get("phase"), "kind": state.get("kind"), "hours": hours}

    counts = {k: len(item[k]) for k in ("added", "moved", "changed", "removed")}
    out = {
        "monday": item["monday"],
        "week": item["week"],
        "before": side(item["before"], was),
        "after": side(item["after"], now),
        "sessions": counts,
    }
    if sessions:
        out["list"] = {k: item[k] for k in ("added", "moved", "changed", "removed")}
    return out


def _race_windows(
    engine: Engine,
    changes: dict[str, list[dict[str, Any]]],
    before_races: list[dict[str, Any]],
    after_races: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Per race (before or after the edit): the weeks around it, phase and kind before and
    after, so the taper and recovery difference shows."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_week

    plan_id = plan_model.current_plan_id(engine)
    with engine.connect() as conn:
        stored = {
            r["monday"].isoformat(): {"phase": r["phase"], "kind": r["kind"]}
            for r in conn.execute(
                select(plan_week.c.monday, plan_week.c.phase, plan_week.c.kind).where(
                    plan_week.c.plan_id == plan_id
                )
            ).mappings()
        }
    after: dict[str, dict[str, Any] | None] = dict(stored)
    for item in changes["weeks"]:
        state = item["after"]
        after[item["monday"]] = (
            {"phase": state.get("phase"), "kind": state.get("kind")} if state else None
        )
    by_id: dict[str, dict[str, Any]] = {}
    for when, found in (("before", before_races), ("after", after_races)):
        for r in found:
            entry = by_id.setdefault(
                str(r.get("race_id") or r["source_id"]),
                {"title": r["title"], "priority": None, "date": None, "date_before": None},
            )
            if when == "before":
                entry["date_before"] = r["date"].isoformat()
                entry["priority_before"] = r.get("priority")
            else:
                entry["date"] = r["date"].isoformat()
                entry["priority"] = r.get("priority")
                entry["title"] = r["title"]
    out = []
    for entry in by_id.values():
        days = [date.fromisoformat(d) for d in (entry["date_before"], entry["date"]) if d]
        first = min(days) - timedelta(days=min(days).weekday() + 7 * RACE_WEEKS_BEFORE)
        last = max(days) - timedelta(days=max(days).weekday() - 7 * RACE_WEEKS_AFTER)
        weeks = []
        monday = first
        while monday <= last:
            key = monday.isoformat()
            was, now = stored.get(key), after.get(key)
            if was or now:
                weeks.append({"monday": key, "before": was, "after": now})
            monday += timedelta(days=7)
        entry["weeks"] = weeks
        entry["changed"] = any(w["before"] != w["after"] for w in weeks) or (
            entry["date"] != entry["date_before"]
            or entry.get("priority") != entry.get("priority_before")
        )
        out.append(entry)
    return sorted(out, key=lambda e: e["date"] or e["date_before"] or "")


def _unused_preferences(
    before: dict[str, Any], after: dict[str, Any] | None, language: str = "nl"
) -> list[dict[str, Any]]:
    """The stored choices the builder no longer uses (#335, #339), as one warning: ``keys``,
    and ``removed`` when this change leaves them out (the builder form's save does)."""
    from vibesynergy.query import plan_builder, plan_preferences

    keys = plan_builder.unused(before)
    if not keys:
        return []
    left = plan_builder.unused(after if after is not None else before)
    if language == "en":
        return [
            {
                "kind": "preferences_unused",
                "keys": keys,
                "removed": not left,
                "text": "No longer used in the plan builder: "
                + plan_preferences.unused_text(keys, language)
                + (
                    "; this change removes them."
                    if not left
                    else "; the plan ignores them and saving next time removes them."
                ),
            }
        ]
    return [
        {
            "kind": "preferences_unused",
            "keys": keys,
            "removed": not left,
            "text": "Niet meer gebruikt in de schemabouwer: "
            + plan_preferences.unused_text(keys)
            + (
                "; deze wijziging haalt ze weg."
                if not left
                else "; het schema negeert ze en de volgende keer opslaan haalt ze weg."
            ),
        }
    ]


def _warnings(flags: list[dict[str, Any]], language: str = "nl") -> list[dict[str, Any]]:
    """The revision's flags as warnings for the preview (the same words as its entry), in
    ``language`` (#273): Dutch is the stored text, English is written from the flag's values."""
    from vibesynergy.query import plan_revision, plan_texts

    out = []
    for flag in flags:
        kind = flag.get("kind")
        if kind == "large_beyond_horizon":
            out.append({"kind": kind, "weeks": flag.get("weeks"), "sessions": flag.get("sessions")})
        elif kind == "setting":
            out.append(
                {
                    "kind": kind,
                    "setting": flag.get("setting"),
                    # A value you chose, or (mobility and core, #339) the method's.
                    **(
                        {"from_method": flag["from_method"]}
                        if "from_method" in flag
                        else {"chosen": flag.get("chosen")}
                    ),
                    "used": flag.get("used"),
                    "text": plan_texts.text(flag, language) or plan_revision.setting_text(flag),
                }
            )
        elif kind == "kb_rule_missing":
            out.append(
                {
                    "kind": kind,
                    "rule": flag.get("rule"),
                    "text": plan_texts.text(flag, language),
                }
            )
        elif plan_texts.shown(flag):
            out.append({"kind": kind, "text": plan_texts.text(flag, language)})
        elif kind in (
            "mobility",
            "core",
            "method",
            "incomplete",
            "limits",
            "relocated",
            "preferences",
            "preference",
            "beyond_window",
            "equipment",
        ) and flag.get("text"):
            # Complete weeks (#268): what moved, what could not be placed, the limits; the
            # day and time preferences (#270): where they landed and what was not met; the
            # swims left out for want of a pool (#256).
            out.append({"kind": kind, "text": plan_texts.text(flag, language)})
        elif kind == "block" and flag.get("text"):
            # A race block that does not fit, with the athlete's choices (#254).
            out.append(
                {
                    k: flag.get(k)
                    for k in ("kind", "text", "reason", "reasons", "race", "key", "choices")
                }
                | {"text": plan_texts.text(flag, language)}
            )
    return out


def plan_language(data_dir: Any) -> str:
    """The language of the plan's warnings: the one chosen in the portal, else Dutch."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import kb_language

    return kb_language.pick_language(prefs.load(data_dir).get("language"))


def _choice_edits(
    warnings: list[dict[str, Any]], current: dict[str, Any], rows: list[dict[str, Any]]
) -> None:
    """Each choice of a block warning as the edit that makes it (#254), for the page to add
    to the preview: ``finish`` or ``accept`` in the builder's ``race_blocks``, ``hours`` in
    the hours range, ``C`` as the race's priority (``pending``: the race being added)."""
    pending = {item["id"] for item in rows if item["row"] is not None}
    for w in warnings:
        if w.get("kind") != "block" or not w.get("choices"):
            continue
        race = w.get("race") or {}
        for c in w["choices"]:
            if c["choice"] in ("finish", "accept"):
                chosen = {**(current.get("race_blocks") or {}), w["key"]: c["choice"]}
                c["edit"] = {"subject": SETTINGS, "settings": {"race_blocks": chosen}}
            elif c["choice"] == "hours":
                c["edit"] = {
                    "subject": SETTINGS,
                    "settings": {"hours_min": c["hours_min"], "hours_max": c["hours_max"]},
                }
            elif c["choice"] == "C":
                ident = race.get("id")
                if ident in pending and str(ident).startswith("~pending"):
                    c["edit"] = {"pending": True, "values": {"priority": "C"}}
                else:
                    c["edit"] = {
                        "subject": RACE,
                        "action": "change",
                        "id": ident,
                        "values": {"priority": "C"},
                    }


def _new_sports(engine: Engine, season: dict[str, Any], current: dict[str, Any]):
    """The sports a race block adds that the athlete has not answered for yet (#254): whether
    to add the sport, and with which sport method."""
    from vibesynergy.query import race_blocks, workout_method

    answered = set(current.get("block_sports") or {}) | set(current.get("sport_methods") or {})
    out = []
    workout = None
    for sport, suggested in sorted((season.get("block_methods") or {}).items()):
        if sport in answered:
            continue
        workout = workout or workout_method.load(engine)
        out.append(
            {
                "sport": sport,
                "races": [
                    b["race"]["title"] for b in season.get("blocks") or [] if b["sport"] == sport
                ],
                "suggested": suggested,
                "methods": race_blocks.method_choices(engine, sport, workout),
                "block_sports": dict(current.get("block_sports") or {}),
                "sport_methods": dict(current.get("sport_methods") or {}),
            }
        )
    return out


def _summarise(engine: Engine, today: date, out: dict[str, Any], done: dict[str, Any]) -> None:
    """The counts and the per-week lines of a dry run, into the preview ``out``."""
    from vibesynergy.query import plan_revision, season_chart

    out["counts"] = done["counts"]
    drawn = season_chart.week_states(engine, done["changes"], today)
    listed = 0
    for item in map(_pair_moves, plan_revision.week_summary(done["changes"])):
        has = any(item[k] for k in ("added", "moved", "changed", "removed"))
        few = has and listed < LIST_WEEKS
        out["weeks"].append(_week_line(item, drawn.get(item["monday"]), sessions=few))
        listed += 1 if has else 0
        for k in out["sessions"]:
            out["sessions"][k] += len(item[k])


def _first_weeks(
    engine: Engine, changes: dict[str, list[dict[str, Any]]], first: date
) -> list[dict[str, Any]]:
    """The sessions of the first weeks as they would be, by day: what is stored with the
    changes over it."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session as t

    last = first + timedelta(weeks=LIST_WEEKS) - timedelta(days=1 + first.weekday())
    plan_id = plan_model.current_plan_id(engine)
    with engine.connect() as conn:
        rows = conn.execute(
            select(t).where(t.c.plan_id == plan_id, t.c.date.between(first, last))
        ).mappings()
        found: dict[str, Any] = {r["id"]: dict(r) for r in rows}
    found |= {item["id"]: item["after"] for item in changes["sessions"]}
    weeks: dict[str, list[dict[str, Any]]] = {}
    for s in found.values():
        if not s or s["status"] != "planned":
            continue
        day = date.fromisoformat(str(s["date"]))
        if first <= day <= last:
            line = {"date": day.isoformat(), "seconds": s.get("duration_s")}
            monday = (day - timedelta(days=day.weekday())).isoformat()
            weeks.setdefault(monday, []).append({**line, "name": s["name"], "sport": s["sport"]})
    return [
        {"monday": monday, "sessions": sorted(weeks[monday], key=lambda s: s["date"])}
        for monday in sorted(weeks)
    ]


def _preview_cause(
    chosen: dict[str, Any] | None, before: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    """The preview's cause: like the real one, a settings change names its keys, so the
    preview shows what the revision would do, a local change included (#739). With a race in
    the same change no setting is local."""
    if chosen is None:
        return {"kind": RACE}
    keys = sorted(k for k in set(chosen) | set(before) if chosen.get(k) != before.get(k))
    if not keys:
        return {"kind": SETTINGS}
    races = [{"kind": RACE}] if rows else []
    return {"kind": SETTINGS, "items": [*races, {"kind": SETTINGS, "settings": keys}]}


def preview(
    engine: Engine,
    data_dir: Any,
    today: date,
    edits: list[dict[str, Any]],
    *,
    horizon_end: date | None = None,
    drawn: dict[str, Any] | None = None,
    previewed: bool = True,
) -> dict[str, Any]:
    """What ``edits`` would change in the season plan, by a dry run of the one engine with
    the edits applied in memory. Nothing is written. ``drawn`` takes what the season chart
    draws the plan before and after from (``season_chart.compare``), beside the answer: the
    token is made from the answer alone. ``previewed``: False when the change is then carried
    out without the athlete confirming this preview (``plan_builder.apply``)."""
    from vibesynergy.query import (
        horizon,
        plan_builder,
        plan_goal,
        plan_guard,
        plan_model,
        races,
        template_season,
    )

    checked = check_all(engine, edits)
    check_choices(engine, data_dir, today, checked)
    chosen, rows = _pending(engine, data_dir, checked)
    states = _states(engine, checked, rows)
    horizon_end = horizon_end or horizon.window(data_dir, today)[1]
    out: dict[str, Any] = {
        "edits": [
            {"subject": subject_of(e), "action": e.get("action"), "title": title_of(engine, e)}
            for e in checked
        ],
        "plan": plan_model.current_plan_id(engine) is not None,
        "new_plan": False,  # there is no plan yet and these settings make the first one
        "no_race": False,  # the error is that the settings say "no race" (none is built then)
        "error": None,
        # What falls short of the goal (``plan_goal``): such a change is not carried out.
        "blocked": None,
        "broken": False,  # the build would leave a part of the plan broken (``plan_guard``)
        "from_day": None,
        "counts": {"weeks": 0, "targets": 0, "sessions": 0},
        "sessions": {"added": 0, "moved": 0, "changed": 0, "removed": 0},
        "agreed": 0,  # sessions that stay as the athlete or the AI coach changed them
        "weeks": [],
        "races": [],
        "warnings": [],
        # Where the build starts from (#251): None with "build on recent training" off.
        "start_point": None,
        "glance": None,  # a first plan in a few numbers (``plan_builder.glance``)
        # Race blocks for B and C races in another sport (#254), and the sports a block
        # adds that wait for the athlete's answer (add it, and with which method).
        "blocks": [],
        "new_sports": [],
        "horizon_end": horizon_end.isoformat(),
    }
    if all(event_edit(engine, e) for e in checked):
        return out  # events only (#424): the plan stays as it is
    before = plan_builder.chosen_settings(data_dir)
    out["warnings"] = _unused_preferences(before, chosen, plan_language(data_dir))
    if chosen is not None and template_season.answers_only(engine, today, before, chosen):
        out["answers_only"] = True  # they are kept; the plan does not follow from them
        return out
    before_races = races.rows(engine, today, since=today)
    with plan_builder.pending(chosen), races.pending(rows):
        after_races = races.rows(engine, today, since=today)
        first = first_day(
            engine,
            today,
            settings=chosen is not None,
            states=states,
            last=_last_race(engine, today),
        )
        out["from_day"] = first.isoformat()
        if not out["plan"]:
            if not makes_plan(chosen, before):
                return out
            out["new_plan"] = True
        try:
            done = plan_builder.apply(
                engine,
                data_dir,
                today,
                reason="preview",
                author="preview",
                cause=_preview_cause(chosen, before, rows),
                from_day=first,
                horizon_end=horizon_end,
                dry_run=True,
                create=out["new_plan"],
                previewed=previewed,
            )
        except ValueError as exc:
            out["error"] = str(exc)
            goal = plan_builder.chosen_settings(data_dir).get("goal") or {}
            out["no_race"] = bool(goal.get("none"))
            if isinstance(exc, plan_goal.NotWhole):
                out["blocked"] = {
                    **exc.public(),
                    # The weekly hours that would do; None: no number of hours looked at does.
                    "hours": plan_builder.enough_hours(engine, data_dir, today, first),
                }
            if isinstance(exc, plan_builder.Stays):  # a plan template cannot hold it
                out["stays"] = {
                    "text": exc.said(plan_language(data_dir)),
                    "reasons": exc.flag["reasons"],
                    # Not enough time for the goal: what the athlete stores to go on all the same.
                    **{k: exc.flag[k] for k in ("short_of_goal",) if k in exc.flag},
                }
                if no_time := template_season.no_time(engine, exc.flag, plan_language(data_dir)):
                    out["stays"]["no_time"] = no_time
                if blocked := template_season.blocked(exc.flag, plan_language(data_dir)):
                    out["stays"]["blocked"] = blocked
            out["broken"] = isinstance(exc, plan_guard.Broken)
            return out
        now = plan_builder.chosen_settings(data_dir)
    changes = done["changes"]
    current = plan_model.current_plan_id(engine)
    days = [w["monday"] for w in changes["weeks"]]
    if drawn is not None and (current or days):  # else there is no plan to draw
        drawn.update(
            changes=changes,
            settings=now,
            races_before=before_races,
            races_after=after_races,
            plan_id=current or "new",
            new_plan=None
            if current
            else {
                "start": date.fromisoformat(min(days)),
                "end": date.fromisoformat(max(days)) + timedelta(days=6),
            },
        )
    out["start_point"] = (done.get("season") or {}).get("start_point")
    template = (done.get("season") or {}).get("template")
    if template is not None:  # only with a plan template chosen
        out["template"] = template
        out["unchanged"] = not rows and chosen == before  # it would store nothing
    if out["new_plan"] or (template or {}).get("fresh"):
        out["glance"] = (done.get("season") or {}).get("glance")
    if template is not None and out["glance"]:
        out["first_weeks"] = _first_weeks(engine, changes, first)
    _summarise(engine, today, out, done)
    whose = ("agreement", "hand_edit", "coach")
    kept = [k for k in done.get("kept") or [] if k.get("session") and k["why"] in whose]
    out["agreed"] = sum(1 for k in kept if k["date"] >= out["from_day"])
    out["races"] = _race_windows(engine, changes, before_races, after_races)
    out["warnings"] = _unused_preferences(before, chosen, plan_language(data_dir)) + _warnings(
        done["flags"], plan_language(data_dir)
    )
    _choice_edits(out["warnings"], now, rows)
    season = done.get("season") or {}
    out["blocks"] = season.get("blocks") or []
    out["new_sports"] = _new_sports(engine, season, now)
    return out


# --- binding a carried-out change to the preview the athlete saw ----------------------------------


def base_version(engine: Engine, data_dir: Any, today: date) -> dict[str, Any]:
    """What a preview rests on besides the edits: the plan, its newest revision, the builder
    settings and the races. A second tab, a sync or the AI coach that changes one of them
    changes this."""
    from vibesynergy.query import plan_model, plan_revision, races

    newest = plan_revision.latest(engine, 1)
    from vibesynergy.query import plan_builder

    return {
        "plan": plan_model.current_plan_id(engine),
        "revision": newest[0]["id"] if newest else None,
        "settings": plan_builder.chosen_settings(data_dir),
        "races": races.rows(engine, today, since=today),
    }


def token(engine: Engine, data_dir: Any, today: date, inputs: Any, found: dict[str, Any]) -> str:
    """A digest of the input edits, the plan's base version and the resulting change list: a
    preview carries it, and carrying the change out sends it back (``commit``), so the
    athlete confirms what was shown and nothing else."""
    body = {
        "inputs": inputs,
        "base": base_version(engine, data_dir, today),
        "result": found,
    }
    text = json.dumps(body, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def preview_with_token(
    engine: Engine,
    data_dir: Any,
    today: date,
    edits: list[dict[str, Any]],
    drawn: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``preview`` and its ``token``."""
    found = preview(engine, data_dir, today, edits, drawn=drawn)
    return {**found, "token": token(engine, data_dir, today, edits, found)}


def stale(
    engine: Engine,
    data_dir: Any,
    today: date,
    edits: list[dict[str, Any]],
    seen: str | None,
    drawn: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """None when the preview the athlete saw (``seen``, its token) is still what the edits
    would do (or no token was sent); else the new preview with its token."""
    if not seen:
        return None
    now = preview_with_token(engine, data_dir, today, edits, drawn)
    return None if now["token"] == seen else now


# --- saving and carrying out --------------------------------------------------------------------


def makes_plan(now: dict[str, Any] | None, before: dict[str, Any]) -> bool:
    """Whether a settings change makes the athlete's first plan: what the season is built from
    changed. The equipment and the agreements only fit a plan that is there, and where the
    athlete is asks for no plan by itself, unless the answers say when it starts."""
    from vibesynergy.query import equipment_plan, standing_agreements, template_season

    if now is None:
        return False
    keys = {k for k in {*now, *before} if now.get(k) != before.get(k)}
    start = template_season.START
    if start in keys and (now.get(start) or {}).get(template_season.AGAIN):
        return True
    return bool(keys - {equipment_plan.KEY, standing_agreements.KEY, start})


def refuse_half(engine: Engine, data_dir: Any, today: date, edits: list[dict[str, Any]]) -> None:
    """Refuse, before anything is saved, a settings change whose plan would not hold what
    the goal asks (``plan_goal``), or that the template of the plan under way cannot hold
    (``template_season``): the settings and the plan stay as they are. Races and events do
    not rebuild the plan, so they always go in."""
    from vibesynergy.query import (
        equipment_plan,
        plan_builder,
        plan_guard,
        standing_agreements,
        template_season,
    )

    # Of these only a pool the athlete never has is something a template cannot hold.
    local = {equipment_plan.KEY: template_season.EQUIPMENT, standing_agreements.KEY: ""}
    keys = {k for e in edits if e.get("subject") == SETTINGS for k in e.get("settings") or {}}
    small = keys <= set(local)  # these do not build the season again
    if not keys or (small and not template_season.in_use(engine)):
        return
    found = preview(engine, data_dir, today, edits)
    stays = found.get("stays")
    if stays and (not small or {local[k] for k in keys} & set(stays["reasons"])):
        raise ChangeError(found["error"], code=plan_builder.Stays.code, values=stays)
    if small:
        return
    if found["blocked"]:
        raise ChangeError(found["error"], code="not_whole", values=found["blocked"])
    if found["broken"]:
        raise ChangeError(found["error"], code=plan_guard.Broken.code)


# What only means something together: a newer choice in one of these was made with the others
# as they were then.
RACE_KEYS = frozenset({"goal", "sport", "distance", "type", "custom", "method", "sport_methods"})


def put_back(data_dir: Any, before: dict[str, Any], wrote: dict[str, Any]) -> None:
    """Every builder setting this change wrote gets its value from ``before`` again, each only
    while it still has the value it ``wrote``: a newer choice of the athlete stays, and what
    it was made with (the race and its sport, distance and method; weekly hours that would
    end up the other way round). Both are read under the lock of the write itself. What went
    along with it (the kilometres of a race that is no longer the goal) comes back too."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder

    with prefs.LOCK:
        now = plan_builder.chosen_settings(data_dir)
        keys = {k for k in {*before, *wrote} if before.get(k) != wrote.get(k)}
        newer = {k for k in {*now, *wrote} if now.get(k) != wrote.get(k)}
        if newer & RACE_KEYS:
            newer |= RACE_KEYS
        mine = keys - newer
        kept = {k: v for k, v in now.items() if k not in mine}
        after = {**kept, **{k: before[k] for k in mine if k in before}}
        try:
            plan_builder.check_hours_order(after)
        except ValueError:
            hours = {"hours_min", "hours_max"}
            after = {k: v for k, v in after.items() if k not in hours}
            after |= {k: v for k, v in now.items() if k in hours}
        prefs.save(data_dir, {"plan_builder": after})


def take_back(
    data_dir: Any,
    before: dict[str, Any],
    wrote: dict[str, Any],
    followed: dict[str, Any],
) -> None:
    """The plan did not take a settings change after all (``follow``'s ``refused``: it moved
    just then): the settings go back (``put_back``), so they never say something else than
    the plan, and the caller hears why. ``wrote``: the settings as this change saved them."""
    if followed.get("refused"):
        put_back(data_dir, before, wrote)
        raise ChangeError(
            str(followed["error"]), code=followed["refused"], values=followed.get("stays")
        )


def save_settings(
    data_dir: Any,
    settings: dict[str, Any],
    *,
    engine: Engine | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Merge checked builder settings over the stored ones; returns the keys that changed
    value (an AI coach's change, or an approved proposal). With ``engine`` the main race,
    sport and method are checked again against what is stored now (#339): a proposal held
    for approval is applied later, over settings that may have changed meanwhile. Removing
    a choice no longer used (#335, #339) changes nothing in the plan, so it is not
    ``changed``."""
    return store_settings(data_dir, settings, engine=engine, today=today)[0]


def store_settings(
    data_dir: Any,
    settings: dict[str, Any],
    *,
    engine: Engine | None = None,
    today: date | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """``save_settings`` with all settings as they were and as it wrote them, for
    ``put_back``."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder

    checked = plan_builder.validate(settings, removals=True)
    with prefs.LOCK:
        stored = plan_builder.chosen_settings(data_dir)
        if engine is not None:
            when = today or user_today()
            plain = {k: v for k, v in checked.items() if v is not None}
            plan_builder.check_choices(
                engine,
                {**plan_builder.defaults(engine, when), **stored, **plain},
                plan_builder.goal_races(engine, when),
                plain,
            )
        unused = set(plan_builder.UNUSED_SETTINGS) | {"rest_days"}
        changed = sorted(
            k for k, v in checked.items() if stored.get(k) != v and not (v is None and k in unused)
        )
        wrote = plan_builder.merge_settings(stored, checked)
        prefs.save(data_dir, {"plan_builder": wrote})
    return {"settings": checked, "changed": changed, "written": True}, stored, wrote


def _save(
    engine: Engine, data_dir: Any, edits: list[dict[str, Any]], *, author: str, reason: str
) -> list[dict[str, Any]]:
    """Save the edits (builder settings in the prefs, races through ``race_events``). The races
    first: one that is refused leaves the settings as they were. An item of the settings has
    them ``before`` and as it ``wrote`` them."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder, race_events

    out = []
    for edit in sorted(edits, key=lambda e: e["subject"] == SETTINGS):
        if edit["subject"] == SETTINGS:
            with prefs.LOCK:
                before = plan_builder.chosen_settings(data_dir)
                wrote = plan_builder.merge_settings(before, edit["settings"])
                prefs.save(data_dir, {"plan_builder": wrote})
            keys = sorted(edit["settings"])
            out.append({"subject": SETTINGS, "keys": keys, "before": before, "wrote": wrote})
            continue
        try:
            if edit["action"] == "add":
                done = race_events.add(engine, edit["values"], reason=reason, author=author)
            elif edit["action"] == "change":
                done = race_events.change(
                    engine,
                    edit["id"],
                    edit["values"],
                    reason=reason,
                    author=author,
                    scope=edit.get("scope"),
                )
            else:
                done = race_events.delete(
                    engine, edit["id"], reason=reason, author=author, scope=edit.get("scope")
                )
        except race_events.RaceError as exc:
            raise _race_error(exc) from exc
        out.append(
            {
                "subject": RACE,
                "action": edit["action"],
                "race": done["race"],
                "audit_id": done.get("audit_id"),
            }
        )
    return out


def request_text(engine: Engine, requested_by_athlete: bool, request_ref: str | None) -> str | None:
    """The athlete's request behind an AI coach's change (#245), checked for shape: his
    words, or ``comment:<id>`` of a comment that exists (its text is quoted). None when the
    change was not asked for."""
    from vibesynergy.store.schema import change_comment

    ref = " ".join(str(request_ref or "").split())
    if not requested_by_athlete:
        if ref:
            raise ChangeError("request_ref goes with requested_by_athlete=true")
        return None
    if not ref:
        raise ChangeError(
            "requested_by_athlete needs request_ref: the athlete's words, or comment:<id>"
        )
    if ref.startswith("comment:"):
        number = ref.removeprefix("comment:").strip()
        with engine.connect() as conn:
            found = (
                conn.execute(
                    select(change_comment.c.text).where(change_comment.c.id == int(number))
                )
                .scalars()
                .first()
                if number.isdigit()
                else None
            )
        if not found:
            raise ChangeError(f"request_ref {ref}: there is no such comment")
        ref = " ".join(str(found).split())
    return ref[:REQUEST_LIMIT]


def limit_sessions(
    engine: Engine,
    today: date,
    *,
    reason: str,
    author: str,
    cause: dict[str, Any],
    horizon_end: date,
    revision: int | None = None,
    rebuilt_from: date | None = None,
    language: str = "nl",
    data_dir: Any = None,
    put_back: bool = False,
    again: bool = True,
) -> dict[str, Any]:
    """The sessions the athlete's limits change now (#332, ``limits.plan_sessions``), from
    tomorrow: into ``revision`` when there is one (the builder's, or a replan run's: one
    entry, one undo), else as a revision of their own with ``cause``. Returns
    ``{"revision", "rebuilt", "taken_out", "emptied"}``, with ``error`` when it could not be
    written. ``put_back``: what an ended or changed limit took out comes back, this week too.
    A limit holds at once: when the plan moves just then, it is worked out again."""
    from vibesynergy import i18n
    from vibesynergy.query import limits, plan_model, plan_revision

    asked = reason
    plan_id = plan_model.current_plan_id(engine)
    read_at = plan_model.version_now(engine, plan_id)
    if revision and not plan_revision.is_applied(engine, int(revision)):
        # Undone meanwhile: the limit still holds, in a revision of its own, and also for the
        # sessions the rebuild had made and that are the old ones again.
        revision = rebuilt_from = None
    found = limits.plan_sessions(
        engine, today, rebuilt_from=rebuilt_from, data_dir=data_dir, put_back=put_back
    )
    changed: dict[str, Any] = {k: found.get(k) or [] for k in ("sessions", "weeks", "targets")}
    out: dict[str, Any] = {
        "revision": None,
        "rebuilt": found["rebuilt"],
        "taken_out": found["taken_out"],
        "emptied": found.get("emptied", 0),
    }
    if found.get("emptied"):
        # Said in the revision: a session went because no exercise of it was left.
        dropped = i18n.translator(language)(
            "{n} session(s) dropped: the limits leave none of their exercises", n=found["emptied"]
        )
        reason = f"{reason} ({dropped})"
    if not found["sessions"]:
        out["revision"] = revision
        return out
    try:
        if revision:
            plan_revision.amend(
                engine,
                int(revision),
                reason=reason,
                author=author,
                today=today,
                horizon_end=horizon_end,
                **changed,
                language=language,
                read_at=read_at,
                limit=True,
            )
            out["revision"] = int(revision)
        else:
            done = plan_revision.apply(
                engine,
                reason=reason,
                author=author,
                cause=cause,
                today=today,
                horizon_end=horizon_end,
                **changed,
                language=language,
                read_at=read_at,
                limit=True,
            )
            out["revision"] = done.get("revision")
    except (LookupError, ValueError) as exc:
        if again and plan_model.version_now(engine, plan_id) != read_at:
            return limit_sessions(
                engine,
                today,
                reason=asked,
                author=author,
                cause=cause,
                horizon_end=horizon_end,
                revision=revision,
                rebuilt_from=rebuilt_from,
                language=language,
                data_dir=data_dir,
                put_back=put_back,
                again=False,
            )
        out["error"] = str(exc)
    return out


def follow(
    rt: Any,
    *,
    races: list[tuple[str, dict[str, Any] | None]] | None = None,
    settings: list[str] | None = None,
    limits: dict[str, list[str]] | None = None,
    author: str,
    today: date,
    request: str | None = None,
    interrupted: dict[str, Any] | None = None,
    equipment_before: dict[str, Any] | None = None,
    agreements_before: dict[str, Any] | None = None,
    agreements_after: dict[str, Any] | None = None,
    choice: dict[str, Any] | None = None,
    queue: bool = True,
    previewed: bool = False,
) -> dict[str, Any]:
    """After a change was saved on purpose: the season engine runs at once from the first
    affected week (one revision with its notice), then the replan is queued without the
    quiet wait so the AI coach fine-tunes that revision. ``races``: each changed race or
    event's id with its state before (``{"date", "priority", "kind"}``, None for a new
    one); ``settings``: the builder setting keys that changed; ``limits`` (#332): the
    athlete's limits ``added``, ``changed`` or ``ended``, with ``sports`` the ones whose
    paused sports changed (only those rebuild the season; the others change only the
    sessions they touch, ``limit_sessions``); ``request``: the athlete's
    words when he asked the AI coach for it (quoted in the reason); ``interrupted``: the
    revision this change interrupted (#267), for the AI coach. When only ``equipment``
    changed, the season stays and the coming days' sessions follow (``equipment_plan``);
    ``equipment_before`` is the choice before it, for the undo. So too for the standing
    agreements about exercises (``standing_agreements``, ``agreements_before``; as this change
    wrote them: ``agreements_after``, so its undo leaves a newer choice alone).
    ``choice``: the settings before and after the change (``template_season.choice``), so the
    undo of the plan it makes puts them back.
    ``queue``: False when another change that queues the replan follows right after.
    ``previewed``: the athlete confirmed a preview of this change (``plan_builder.apply``).

    Inside the AI coach's replan run the change goes into that run's revision instead, and
    nothing is queued (that run is the replan). While another revision runs, the change
    waits for it (``replan.hold``, #267): ``behind`` says which, and the builder follows it
    when that one ends, from the state it left."""
    from vibesynergy import i18n
    from vibesynergy.coach_runner import contract as harness_contract
    from vibesynergy.coach_runner import replan
    from vibesynergy.query import (
        equipment_plan,
        event_gone,
        horizon,
        plan_builder,
        plan_goal,
        plan_guard,
        plan_model,
        race_events,
        standing_agreements,
        template_season,
    )

    engine, data_dir = rt.engine, rt.settings.data_dir
    found: dict[str, Any] = {}
    states: list[dict[str, Any]] = []
    added, changed = [], []
    for ident, before in races or []:
        (changed if before else added).append(ident)
        if before:
            states.append(before)
        now_info = _info(race_events.get(engine, ident))
        if now_info:
            states.append(now_info)
    if added or changed:
        found["races"] = {k: v for k, v in (("added", added), ("changed", changed)) if v}
    if settings:
        found["settings"] = {"changed": sorted(settings)}
    limits = {k: list(v) for k, v in (limits or {}).items() if v}
    if limits:
        found["limits"] = limits
    out: dict[str, Any] = {"revision": None, "queued": None, "error": None}
    if not found:
        return out
    cause = replan.cause_of(rt, found)
    tr = i18n.for_settings(rt.settings)
    reason = cause["text"]
    if request:
        reason = f"{reason}. " + tr('On your request: "{words}"', words=request)
    cause = {k: cause[k] for k in ("kind", "kinds", "text", "items")}
    if request:
        cause["request"] = request
    if choice:
        cause[template_season.CHOICE] = choice
    run = harness_contract.current_run() or {}
    in_replan = run.get("task") == replan.TASK
    if races and not settings and not limits:
        # Races and events only (#424): the plan stays; no replan is queued. The AI coach
        # revises the weeks around them when the athlete asks. Except that the future
        # sessions of an event that is gone leave the plan as one revision (#751).
        if plan_model.current_plan_id(engine) and not in_replan:
            gone = event_gone.sync(engine, today, settings=rt.settings)
            out["revision"] = gone["revision"]
            if gone.get("error"):
                out["error"] = gone["error"]
            if gone["revision"]:
                jobs = getattr(rt, "jobs", None)
                if jobs is not None:
                    plan_model.mirror_soon(jobs)
                out["queued"] = replan.queue_now(
                    rt, revision=gone["revision"], request=request, interrupted=interrupted
                )
        return out
    behind = None if in_replan else replan.running(rt)
    if behind is not None:
        out["behind"] = replan.hold(
            rt,
            {
                "kind": "follow",
                "races": [[ident, before] for ident, before in races or []],
                "settings": sorted(settings or []),
                "limits": limits,
                "author": author,
                "request": request,
                "equipment_before": equipment_before,
                "agreements_before": agreements_before,
                "agreements_after": agreements_after,
                **({"choice": choice} if choice else {}),
            },
        )
        out["queued"] = {"queued": False, "why": "behind"}
        return out
    if {*(settings or [])} == {equipment_plan.KEY, standing_agreements.KEY} and not (
        races or limits
    ):  # each its own revision, with its own undo; neither builds the season again
        both = {
            key: follow(
                rt,
                settings=[key],
                author=author,
                today=today,
                request=request,
                interrupted=interrupted,
                equipment_before=equipment_before,
                agreements_before=agreements_before,
                agreements_after=agreements_after,
                queue=queue,
            )
            for key in (equipment_plan.KEY, standing_agreements.KEY)
        }
        for done in both.values():
            out |= {k: v for k, v in done.items() if v is not None}
        return out
    if settings == [equipment_plan.KEY] and not races and not limits:
        mine = int(run["revision"]) if in_replan and run.get("revision") else None
        try:
            out["equipment"] = equipment_plan.fit(
                engine,
                data_dir,
                today,
                author=author,
                reason=tr(equipment_plan.REASON) if not request else reason,
                before=equipment_before,
                revision=mine,
            )
        except (LookupError, ValueError) as exc:  # the choice is saved all the same
            out["error"] = str(exc)
            return out
        out["revision"] = out["equipment"]["revision"]
        if in_replan and out["revision"] and not mine:
            run["revision"] = out["revision"]
        jobs = getattr(rt, "jobs", None)
        if out["equipment"]["revision"] and jobs is not None and not in_replan:
            plan_model.mirror_soon(jobs)
        # Other weights to lift change the loads, which only the replan sets.
        if queue and not in_replan and equipment_plan.weighed(data_dir, equipment_before):
            out["queued"] = replan.queue_now(
                rt, revision=out["revision"], request=request, interrupted=interrupted
            )
        return out
    agreed = standing_agreements.KEY in (settings or [])
    settings = [k for k in settings or [] if k != standing_agreements.KEY]

    def agree(into: int | None) -> str | None:
        """The planned sessions follow the agreements, in the revision of the same change."""
        mine = into or (int(run["revision"]) if in_replan and run.get("revision") else None)
        try:
            found_now = standing_agreements.fit(
                engine,
                data_dir,
                today,
                author=author,
                reason=tr(standing_agreements.REASON) if not request else reason,
                before=agreements_before,
                after=agreements_after,
                revision=mine,
            )
        except (LookupError, ValueError) as exc:  # the agreement is saved all the same
            return str(exc)
        out[standing_agreements.KEY] = found_now
        out["revision"] = found_now["revision"] or out["revision"]
        if in_replan and out["revision"] and not run.get("revision"):
            run["revision"] = out["revision"]
        return None

    if agreed and not settings and not races and not limits:
        # The season stays: only exercises give way.
        if wrong := agree(None):
            out["error"] = wrong
            return out
        jobs = getattr(rt, "jobs", None)
        if out["revision"] and jobs is not None and not in_replan:
            plan_model.mirror_soon(jobs)
        return out
    reshape = bool(limits.get("sports"))
    first = first_day(
        engine,
        today,
        settings=bool(settings) or reshape,
        states=states,
        last=_last_race(engine, today),
    )
    horizon_end = horizon.window(data_dir, today)[1]
    # A limit that changes only exercises leaves the season as it is (#332).
    build = bool(races or settings) or reshape
    rebuilt_from = None
    first_plan = bool(settings) and plan_model.current_plan_id(engine) is None
    if build and (first_plan or plan_model.current_plan_id(engine)):

        def built() -> dict[str, Any]:
            return plan_builder.apply(
                engine,
                data_dir,
                today,
                reason=reason,
                author=author,
                cause=cause,
                from_day=first,
                horizon_end=horizon_end,
                into_revision=int(run["revision"]) if in_replan and run.get("revision") else None,
                create=first_plan,
                previewed=previewed,
            )

        try:
            try:
                done = built()
            except plan_model.PlanMoved:  # somebody else's change came first: build on that
                first_plan = first_plan and plan_model.current_plan_id(engine) is None
                done = built()
        except ValueError as exc:  # no race chosen yet: the change is saved all the same
            out["error"] = str(exc)
            refusals = (plan_guard.Broken, plan_goal.NotWhole, plan_builder.Stays)
            if isinstance(exc, (plan_model.PlanMoved, *refusals)):
                out["refused"] = getattr(exc, "code", "plan_moved")
            if isinstance(exc, plan_builder.Stays):
                out["stays"] = {"text": exc.said(plan_language(data_dir))}
        else:
            out["revision"] = done.get("revision")
            out["new_plan"] = first_plan
            out["counts"] = done.get("counts")
            out["flags"] = done.get("flags")
            rebuilt_from = first
            if in_replan and out["revision"] and not run.get("revision"):
                run["revision"] = out["revision"]
    if agreed and not out.get("refused"):
        # After the season: when the plan does not take that, the agreement goes back with the
        # other settings, and no exercise has changed for it.
        wrong = agree(out["revision"])
        out["error"] = out["error"] or wrong
        jobs = getattr(rt, "jobs", None)
        if out["revision"] and jobs is not None and not in_replan:
            plan_model.mirror_soon(jobs)
    if limits and plan_model.current_plan_id(engine):
        into = out["revision"] or (
            int(run["revision"]) if in_replan and run.get("revision") else None
        )
        out["limits"] = limit_sessions(
            engine,
            today,
            reason=reason,
            author=author,
            cause=cause,
            horizon_end=horizon_end,
            revision=into,
            rebuilt_from=rebuilt_from,
            language=plan_language(data_dir),
            data_dir=data_dir,
            put_back=bool(limits.get("ended") or limits.get("changed")),
        )
        out["revision"] = out["limits"]["revision"] or out["revision"]
        if in_replan and out["revision"] and not run.get("revision"):
            run["revision"] = out["revision"]
    jobs = getattr(rt, "jobs", None)
    if limits and out["revision"] and jobs is not None:
        plan_model.mirror_soon(jobs)  # the changed sessions to intervals.icu and Garmin
    if in_replan or (out.get("refused") and not limits):
        return out
    out["queued"] = replan.queue_now(
        rt, revision=out["revision"], request=request, interrupted=interrupted
    )
    return out


def commit(
    rt: Any,
    edits: list[dict[str, Any]],
    *,
    author: str,
    builder_author: str,
    today: date,
    reason: str,
    when: str | None = None,
    interrupted: dict[str, Any] | None = None,
    seen: str | None = None,
    previewed: bool = False,
) -> dict[str, Any]:
    """Doorvoeren: save the edits, then ``follow`` (the engine at once, the replan queued
    without the quiet wait). ``author`` writes the races (``portal``); ``builder_author``
    the revision (``athlete``: never an agreement the next revision must keep).

    While a revision runs (#267) nothing is carried out without ``when``
    (``RevisionRunning``): ``after`` keeps the edits (``replan.hold``) and carries them out
    as the next revision when that one ends, so the running revision never takes them in
    halfway; ``interrupt`` also stops its AI coach's fine-tuning (the builder's part
    stands), so this one runs next from the combined state. ``interrupted``: the revision
    it interrupted, for the AI coach (``replan.release``).

    ``seen``: the token of the preview the athlete looked at. It is compared with a fresh
    one right here, before anything is written; on a difference nothing is saved and the
    answer is ``changed`` with the new preview and its token, for the athlete to confirm
    again. Without it the change is carried out as before. ``previewed``: the athlete confirmed
    the preview earlier, and the change waited since (``replan.release``)."""
    from vibesynergy.coach_runner import replan
    from vibesynergy.query import (
        equipment_plan,
        plan_model,
        plan_next_block,
        race_events,
        season_chart,
        standing_agreements,
        template_season,
    )

    engine = rt.engine
    checked = check_all(engine, edits)
    check_choices(engine, rt.settings.data_dir, today, checked)
    if when is not None and when not in WHEN:
        raise ChangeError(f"when is one of {', '.join(WHEN)}")
    drawn: dict[str, Any] = {}
    fresh = stale(engine, rt.settings.data_dir, today, edits, seen, drawn)
    if fresh is not None:
        fresh["chart"] = season_chart.of_preview(rt, today, drawn)
        return {"changed": True, "saved": [], "revision": None, "preview": fresh}
    running = replan.running(rt)
    if running is not None and when is None:
        raise RevisionRunning(running)
    if running is not None:
        stopping = replan.interrupt(rt) if when == "interrupt" else None
        item = {
            "kind": "commit",
            "edits": edits,
            "author": author,
            "builder_author": builder_author,
            "reason": reason,
            "previewed": seen is not None or previewed,
        }
        out: dict[str, Any] = {
            "saved": [],
            "revision": None,
            "queued": {"queued": False, "why": "behind"},
            "error": None,
            "behind": replan.hold(rt, item),
        }
        if stopping is not None:
            out["interrupting"] = stopping
        return out
    refuse_half(engine, rt.settings.data_dir, today, edits)
    before = {
        e["id"]: _info(race_events.get(engine, e["id"]))
        for e in checked
        if e["subject"] == RACE and e["action"] != "add"
    }

    saved = _save(engine, rt.settings.data_dir, checked, author=author, reason=reason)
    chosen_before: dict[str, Any] | None = None
    wrote: dict[str, Any] = {}
    races: list[tuple[str, dict[str, Any] | None]] = []
    keys: list[str] = []
    for item in saved:
        if item["subject"] == SETTINGS:
            keys += item["keys"]
            first, wrote = item.pop("before"), item.pop("wrote")
            chosen_before = first if chosen_before is None else chosen_before
        else:
            ident = item["race"]["id"]
            races.append((ident, before.get(ident)))
    # Where the athlete is, and nothing else: kept, and no build that would store something.
    only = template_season.answers_only(engine, today, chosen_before or {}, wrote)
    build = not only and bool(set(keys) - {equipment_plan.KEY, standing_agreements.KEY})
    followed = follow(
        rt,
        races=races,
        settings=[] if only else keys,
        author=builder_author,
        today=today,
        interrupted=interrupted,
        choice=template_season.choice(chosen_before or {}, wrote) if build else None,
        previewed=seen is not None or previewed,
    )
    if only:
        followed["answers_only"] = True
    if not races:
        take_back(rt.settings.data_dir, chosen_before or {}, wrote, followed)
    elif followed.get("refused"):
        # A race stays: it is on the calendar, whatever the plan does. The settings do not.
        put_back(rt.settings.data_dir, chosen_before or {}, wrote)
        saved = [item for item in saved if item["subject"] != SETTINGS]
        why = {k: followed[k] for k in ("error", "refused")}
        followed = {
            **follow(rt, races=races, author=builder_author, today=today, interrupted=interrupted),
            **why,
        }
    if followed.get("revision"):
        plan_next_block.after_change(engine, rt.settings.data_dir)
    jobs = getattr(rt, "jobs", None)
    if jobs is not None and races:
        plan_model.mirror_soon(jobs)  # the races' own copies in intervals.icu
    return {"saved": saved, **followed}


# --- drafts --------------------------------------------------------------------------------------


def _draft_row(engine: Engine, row: Any) -> dict[str, Any]:
    from vibesynergy.query import race_events

    data = dict(row)
    edit = data["edit"]
    stale = None
    if edit.get("subject") == RACE and edit.get("action") != "add":
        found = race_events.get(engine, edit.get("id") or "")
        if found is None or found.get("deleted_at") is not None:
            stale = "gone"
    return {
        "id": data["id"],
        "subject": data["subject"],
        "kind": edit.get("subject"),
        "action": edit.get("action"),
        "race_id": edit.get("id"),
        "title": data["title"],
        "edit": edit,
        "author": data["author"],
        "created_at": data["created_at"].isoformat(),
        "updated_at": data["updated_at"].isoformat(),
        "stale": stale,
    }


def drafts(engine: Engine) -> list[dict[str, Any]]:
    """Every open draft, the builder settings first, then by when it was saved."""
    with engine.connect() as conn:
        rows = conn.execute(select(plan_draft).order_by(plan_draft.c.updated_at)).mappings().all()
    out = [_draft_row(engine, r) for r in rows]
    return sorted(out, key=lambda d: d["kind"] != SETTINGS)


def get_draft(engine: Engine, draft_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        row = conn.execute(select(plan_draft).where(plan_draft.c.id == draft_id)).mappings().first()
    if row is None:
        raise LookupError(f"no draft {draft_id}")
    return _draft_row(engine, row)


def save_draft(
    engine: Engine, edit: Any, *, author: str, draft_id: int | None = None
) -> dict[str, Any]:
    """Store an edit as a draft (Opslaan als concept): it changes nothing. One per
    subject: a new draft for a subject replaces the one there; ``draft_id`` updates that
    draft (Bewerken)."""
    checked = check(engine, edit)
    if draft_id is not None and checked["subject"] == RACE and checked["action"] == "add":
        # Editing a draft of a new race keeps its key, so it stays the same draft.
        old = get_draft(engine, draft_id)
        if old["subject"].startswith("race:new:"):
            checked["key"] = old["subject"].removeprefix("race:new:")
    subject = subject_of(checked)
    title = title_of(engine, checked)
    now = utc_now()
    with engine.begin() as conn:
        if draft_id is not None:
            conn.execute(
                delete(plan_draft).where(
                    plan_draft.c.id == draft_id, plan_draft.c.subject != subject
                )
            )
        same = conn.execute(select(plan_draft.c.id).where(plan_draft.c.subject == subject)).first()
        if same is not None:
            conn.execute(
                update(plan_draft)
                .where(plan_draft.c.id == same[0])
                .values(edit=checked, title=title, author=author, updated_at=now)
            )
            ident = int(same[0])
        else:
            count = len(conn.execute(select(plan_draft.c.id)).all())
            if count >= MAX_DRAFTS:
                raise ChangeError(f"at most {MAX_DRAFTS} drafts: carry out or discard one first")
            ident = int(
                conn.execute(
                    insert(plan_draft)
                    .values(
                        subject=subject,
                        edit=checked,
                        title=title,
                        author=author,
                        created_at=now,
                        updated_at=now,
                    )
                    .returning(plan_draft.c.id)
                ).scalar_one()
            )
    return get_draft(engine, ident)


def discard(engine: Engine, draft_ids: list[int]) -> int:
    """Weggooien: the drafts are gone; nothing else changes."""
    if not draft_ids:
        return 0
    with engine.begin() as conn:
        return conn.execute(delete(plan_draft).where(plan_draft.c.id.in_(draft_ids))).rowcount


def edits_of(engine: Engine, draft_ids: list[int]) -> list[dict[str, Any]]:
    """The edits of these drafts, to preview or carry out together."""
    out = []
    for ident in draft_ids:
        found = get_draft(engine, int(ident))
        if found["stale"]:
            raise ChangeError(f"draft {ident}: its race or event is gone; discard it")
        out.append(found["edit"])
    return out
