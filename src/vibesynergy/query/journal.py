"""Your own diary: notes, the morning check-in and the injury log (phase 6).

Everything here is entered by you, so every write validates its input and raises
``ValueError`` with a message written for the person (or the AI) that entered it. The
warnings on injuries are fixed rules, not a diagnosis: they say when to back off and when to
see someone, never what the problem is.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import Iterator
from contextvars import ContextVar
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from sqlalchemy import Date, and_, case, delete, func, literal, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine
from sqlalchemy.sql.elements import ColumnElement

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import Window, utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.i18n import ENGLISH, Refusal, Translator
from vibesynergy.query import injury_assessment, injury_method, request_memo
from vibesynergy.store.schema import (
    activity,
    activity_link,
    activity_unified,
    checkin,
    injury,
    injury_log,
    note,
)

log = logging.getLogger(__name__)

SUBJECT = 1

# Suggested tags; others are allowed. Analyses group and exclude by tag (e.g. sick days).
SUGGESTED_TAGS = [
    "sick",
    "injury",
    "pain",  # with the pain fields, the portal also logs it in the injury log
    "travel",
    "alcohol",
    "stress",
    "work",
    "heat",
    "bad_sleep",
    "race",
    "vacation",
    "coach_question",  # a question for the coach: answered in its next run
]
MAX_TEXT = 5000

# Days with these tags are left out of personal baselines (and so of anomaly detection's
# norm) by default: being ill is not the normal to compare against.
BASELINE_EXCLUDE_TAGS = ("sick",)

CHECKIN_FIELDS = {
    "sleep_quality": "1 = very poor … 5 = very good",
    "soreness": "1 = none … 5 = very sore",
    "mood": "1 = very low … 5 = very good",
    "stress": "1 = none … 5 = very high",
    "motivation": "1 = none … 5 = very high",
}

# The body map's regions.
BODY_PARTS = [
    "head",
    "neck",
    "shoulder",
    "upper_back",
    "chest",
    "elbow",
    "wrist",
    "hand",
    "abdomen",
    "lower_back",
    "hip",
    "groin",
    "glute",
    "hamstring",
    "quad",
    "knee",
    "it_band",
    "shin",
    "calf",
    "achilles",
    "ankle",
    "foot",
    "heel",
    "toe",
    "other",
]
SIDES = ["left", "right", "both", "none"]
KINDS = ["niggle", "pain", "injury", "illness"]
# The quick "I'm ill" choices (#461). An illness has no body part: it is kept at ``other``,
# side ``none``, with the choice as its title; its pain score is a placeholder (0) that is
# never shown, and the days it covers carry the ``sick`` tag so baselines skip them.
ILLNESSES = ["cold", "fever", "stomach", "other"]
ILLNESS_PART = "other"
AUTHORS = ["user", "coach"]
STATUSES = ["active", "improving", "resolved"]
TIMINGS = ["during", "after", "morning", "rest"]
# The pattern of a pain entry (#328), all optional: unknown stays None, never 0.
FREQUENCIES = ["intermittent", "frequent", "continuous"]
DURATIONS = ["seconds", "minutes", "hours", "persistent"]
CHARACTERS = ["sharp", "dull", "burning", "radiating", "electric"]
COURSES = ["better", "stable", "worse"]
PATTERN_SCORES = ("pain_rest", "pain_movement", "pain_exercise", "pain_after")
PATTERN_FIELDS = (
    *PATTERN_SCORES,
    "pain_exercise_sport",
    "pain_night",
    "frequency",
    "duration",
    "character",
    "provoking",
    "course",
)
MAX_PROVOKING = 10

# Warning rules (see injury_flags).
PAIN_FLAG_ABOVE = injury_assessment.JOURNAL_WARNING_ABOVE  # the register: injury_assessment
WORSENING_DAYS = 3
STALE_DAYS = 7
RECURRENCE_DAYS = 365

NOT_A_DIAGNOSIS = (
    "This is not a diagnosis. Pain that is sharp, keeps getting worse, or changes how you move: "
    "see a physiotherapist or doctor."
)


# Notes ----------------------------------------------------------------------------------


def add_note(
    engine: Engine,
    *,
    text: str,
    start: date,
    end: date | None = None,
    tags: list[str] | None = None,
    activity_id: str | None = None,
    source: str = "cli",
    source_ref: str | None = None,
) -> dict[str, Any]:
    """Add a note, or update it when ``source``/``source_ref`` already exists (imports)."""
    request_memo.forget()  # the tagged days of this request are about to change
    text = _text(text)
    end = end or start
    if end < start:
        raise ValueError("end is before start")
    now = utc_now()
    values = {
        "subject_id": SUBJECT,
        "start_date": start,
        "end_date": end,
        "activity_id": activity_id,
        "text": text,
        "tags": _tags(tags),
        "source": source,
        "source_ref": source_ref,
        "updated_at": now,
    }
    with engine.begin() as conn:
        existing = None
        if source_ref:
            existing = conn.execute(
                select(note.c.id).where(note.c.source == source, note.c.source_ref == source_ref)
            ).scalar()
        if existing:
            conn.execute(update(note).where(note.c.id == existing).values(**values))
            note_id = existing
        else:
            note_id = new_id("note")
            conn.execute(note.insert().values(id=note_id, created_at=now, **values))
    return get_note(engine, note_id)


_KEPT: ContextVar[list[dict[str, Any]] | None] = ContextVar("journal_overwritten", default=None)


@contextlib.contextmanager
def keep_overwritten() -> Iterator[list[dict[str, Any]]]:
    """Collect each note or check-in as it was at the moment a call in this block replaced it.
    Read in the same transaction as the write, so a change just before it is not missed."""
    kept: list[dict[str, Any]] = []
    token = _KEPT.set(kept)
    try:
        yield kept
    finally:
        _KEPT.reset(token)


def _keep(conn: Any, table: Any, where: Any) -> None:
    """The row about to be replaced, for ``keep_overwritten``. Takes the write lock first: the
    row cannot change between this read and the write."""
    kept = _KEPT.get()
    if kept is None:
        return
    conn.execute(update(table).where(where).values(updated_at=table.c.updated_at))
    row = conn.execute(select(table).where(where)).mappings().first()
    if row is not None:
        plain = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
        kept.append(_note_out(plain))


def edit_note(
    engine: Engine,
    note_id: str,
    *,
    text: str | None = None,
    tags: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> dict[str, Any]:
    request_memo.forget()
    current = get_note(engine, note_id)
    values: dict[str, Any] = {"updated_at": utc_now()}
    if text is not None:
        values["text"] = _text(text)
    if tags is not None:
        values["tags"] = _tags(tags)
    new_start = start or date.fromisoformat(current["start_date"])
    new_end = end or (start if start and not end else date.fromisoformat(current["end_date"]))
    if new_end < new_start:
        raise ValueError("end is before start")
    values["start_date"], values["end_date"] = new_start, new_end
    with engine.begin() as conn:
        _keep(conn, note, note.c.id == note_id)
        conn.execute(update(note).where(note.c.id == note_id).values(**values))
    return get_note(engine, note_id)


def delete_note(engine: Engine, note_id: str) -> None:
    request_memo.forget()
    get_note(engine, note_id)
    with engine.begin() as conn:
        conn.execute(delete(note).where(note.c.id == note_id))


def get_note(engine: Engine, note_id: str) -> dict[str, Any]:
    rows = _rows(engine, select(note).where(note.c.id == note_id))
    if not rows:
        raise ValueError(f"no note {note_id!r}")
    return _note_out(rows[0])


def notes(
    engine: Engine, window: Window, tag: str | None = None, *, part: Window | None = None
) -> list[dict[str, Any]]:
    """Notes that overlap the window (a trip that started earlier counts), oldest first.
    With ``part`` only those whose place in the window's feed (``feed_day``) is in it."""
    query = select(note).where(note.c.start_date <= window.end, note.c.end_date >= window.start)
    if part:
        query = query.select_from(_NOTE_AND_WORKOUT).where(
            feed_day(window).between(part.start, part.end)
        )
    rows = _rows(engine, query.order_by(note.c.start_date, note.c.created_at))
    out = [_note_out(r) for r in rows]
    if tag:
        wanted = tag.strip().lower()
        out = [n for n in out if wanted in n["tags"]]
    return _with_activity(engine, out)


_NOTE_AND_WORKOUT = note.outerjoin(
    activity_unified, activity_unified.c.group_id == note.c.activity_id
)


def feed_day(window: Window) -> ColumnElement[date]:
    """The day a note stands under in the Diary's feed of ``window``: that of its workout, when
    the feed has it, else its first day. One from before the window stands at its end."""
    workout = activity_unified.c.local_date
    return case(
        (workout.between(window.start, window.end), workout),
        (note.c.start_date < window.start, literal(window.start, Date)),
        else_=note.c.start_date,
    )


def newest_feed_day(engine: Engine, window: Window, until: date) -> date | None:
    """The newest day up to ``until`` with something in the Diary's feed of ``window``."""
    if until < window.start:
        return None
    workout, checked, day = activity_unified.c.local_date, checkin.c.date, feed_day(window)
    queries = (
        select(func.max(workout)).where(workout.between(window.start, until)),
        select(func.max(checked)).where(checked.between(window.start, until)),
        select(func.max(day))
        .select_from(_NOTE_AND_WORKOUT)
        .where(
            note.c.start_date <= window.end,
            note.c.end_date >= window.start,
            day.between(window.start, until),
        ),
    )
    with engine.connect() as conn:
        found = [conn.execute(query).scalar() for query in queries]
    return max((d for d in found if d), default=None)


def matches(text: str | None, query: str) -> bool:
    """Case-insensitive, on parts of words: the diary's search (#336)."""
    return query.strip().casefold() in (text or "").casefold()


def search_entries(
    engine: Engine, window: Window, query: str, kind: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """The diary's own entries that contain ``query`` in the window: notes (their text or a
    tag) and check-ins (their note). ``kind`` is "note", "checkin" or None for both."""
    q = (query or "").strip()
    if not q:
        return {"notes": [], "checkins": []}
    found_notes = (
        [
            n
            for n in notes(engine, window)
            if matches(n["text"], q) or any(matches(tag, q) for tag in n["tags"])
        ]
        if kind in (None, "", "note")
        else []
    )
    found_checkins = (
        [c for c in checkins(engine, window) if matches(c.get("note"), q)]
        if kind in (None, "", "checkin")
        else []
    )
    return {"notes": found_notes, "checkins": found_checkins}


def _with_activity(engine: Engine, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give each note tied to an activity that workout's date, sport and name: a text
    imported from Strava or Garmin means little in the diary without them. ``activity`` is
    None when the activity is gone (merged away or deleted)."""
    groups = {n["activity_id"] for n in items if n.get("activity_id")}
    if not groups:
        return items
    t = activity_unified
    with engine.connect() as conn:
        found = {
            r.group_id: {
                "id": r.group_id,
                "date": r.local_date.isoformat(),
                "sport": r.sport,
                "name": r.name,
            }
            for r in conn.execute(
                select(t.c.group_id, t.c.local_date, t.c.sport, t.c.name).where(
                    t.c.group_id.in_(groups)
                )
            )
        }
        # A note may carry a source id ("strava:123") instead of the group id.
        missing = [g for g in groups if g not in found and ":" in g]
        aliases: dict[str, str] = {}
        for ident in missing:
            source, _, source_id = ident.partition(":")
            group = conn.execute(
                select(activity_link.c.group_id).where(
                    activity_link.c.source == source, activity_link.c.source_id == source_id
                )
            ).scalar()
            if group:
                aliases[ident] = group
        if aliases:
            for r in conn.execute(
                select(t.c.group_id, t.c.local_date, t.c.sport, t.c.name).where(
                    t.c.group_id.in_(set(aliases.values()))
                )
            ):
                entry = {
                    "id": r.group_id,
                    "date": r.local_date.isoformat(),
                    "sport": r.sport,
                    "name": r.name,
                }
                for ident, group in aliases.items():
                    if group == r.group_id:
                        found[ident] = entry
    for n in items:
        if n.get("activity_id"):
            n["activity"] = found.get(n["activity_id"])
    return items


def notes_for_activity(engine: Engine, activity_id: str) -> list[dict[str, Any]]:
    """Notes tied to one activity (its group id), oldest first: what you wrote about it, plus
    the personal part of a Strava description, so the workout shows the same diary entry the
    Diary page links back to it."""
    rows = _rows(
        engine,
        select(note)
        .where(note.c.activity_id == activity_id)
        .order_by(note.c.start_date, note.c.created_at),
    )
    return [_note_out(r) for r in rows]


def tagged_days(engine: Engine, window: Window, tags: list[str]) -> set[date]:
    """Every date in the window covered by a note with one of these tags (e.g. sick days,
    to leave out of baselines or to explain an anomaly)."""
    wanted = frozenset(t.lower() for t in tags)
    if request_memo.active():
        # One read of the tagged notes per request; each window is cut from those spans.
        spans = request_memo.once(
            ("journal.tag_spans", id(engine), wanted), lambda: _tag_spans(engine, wanted)
        )
    else:
        spans = _tag_spans(engine, wanted, window)
    days: set[date] = set()
    for start, end in spans:
        d = max(start, window.start)
        last = min(end, window.end)
        while d <= last:
            days.add(d)
            d += timedelta(days=1)
    return days


def _tag_spans(
    engine: Engine, wanted: frozenset[str], window: Window | None = None
) -> list[tuple[date, date]]:
    """First and last day of every note with one of the tags (those overlapping ``window``,
    or all of them without one)."""
    query = select(note.c.start_date, note.c.end_date, note.c.tags)
    if window is not None:
        query = query.where(note.c.start_date <= window.end, note.c.end_date >= window.start)
    with engine.connect() as conn:
        return [
            (start, end)
            for start, end, tags in conn.execute(query.order_by(note.c.start_date))
            if wanted & set(tags or [])
        ]


# Check-in -------------------------------------------------------------------------------


def set_checkin(engine: Engine, when: date, **scores: Any) -> dict[str, Any]:
    """Set (part of) a day's check-in; fields left out keep their value.

    A blank note does not create a row. On a day that already has a check-in, a blank
    note clears the stored note.
    """
    text = scores.pop("note", None)
    unknown = set(scores) - set(CHECKIN_FIELDS)
    if unknown:
        raise ValueError(f"unknown check-in fields: {sorted(unknown)}")
    values = {k: v for k, v in scores.items() if v is not None}
    for k, v in values.items():
        if not isinstance(v, int) or not 1 <= v <= 5:
            raise ValueError(f"{k} must be a whole number from 1 to 5 ({CHECKIN_FIELDS[k]})")
    with engine.begin() as conn:
        _keep(conn, checkin, (checkin.c.subject_id == SUBJECT) & (checkin.c.date == when))
        existing = conn.execute(
            select(checkin.c.date).where(checkin.c.subject_id == SUBJECT, checkin.c.date == when)
        ).first()
        if text is not None:
            if text.strip():
                values["note"] = _text(text)
            elif existing is not None:
                values["note"] = None
        if not values:
            raise ValueError(f"give at least one of {', '.join(CHECKIN_FIELDS)} or a note")
        values["updated_at"] = utc_now()
        conn.execute(
            insert(checkin)
            .values(subject_id=SUBJECT, date=when, **values)
            .on_conflict_do_update(index_elements=["subject_id", "date"], set_=values)
        )
    return checkins(engine, Window(when, when))[0]


def set_sleep_incomplete(engine: Engine, when: date, incomplete: bool | None) -> dict[str, Any]:
    """The athlete's choice on the night ending on ``when`` (#53, #100): ``True`` marks it
    as an incomplete measurement, ``False`` says it is right (it beats the automatic sleep
    check, ``query.sleep_quality``), ``None`` undoes the choice. Garmin's record is not
    changed; the choice only decides what counts for the day's advice."""
    values: dict[str, Any] = {
        "sleep_incomplete": None if incomplete is None else bool(incomplete),
        "updated_at": utc_now(),
    }
    with engine.begin() as conn:
        conn.execute(
            insert(checkin)
            .values(subject_id=SUBJECT, date=when, **values)
            .on_conflict_do_update(index_elements=["subject_id", "date"], set_=values)
        )
    return checkins(engine, Window(when, when))[0]


def checkins(
    engine: Engine, window: Window, *, newest_first: bool = False, with_updated_at: bool = True
) -> list[dict[str, Any]]:
    """The morning check-ins of ``window``, one projection for the portal and MCP: dates as
    text, the subject left out (and ``updated_at`` too when ``with_updated_at`` is False)."""
    rows = _rows(
        engine,
        select(checkin)
        .where(checkin.c.date.between(window.start, window.end))
        .order_by(checkin.c.date.desc() if newest_first else checkin.c.date),
    )
    hidden = ("subject_id",) if with_updated_at else ("subject_id", "updated_at")
    return [{k: v for k, v in r.items() if k not in hidden} for r in rows]


# Injuries -------------------------------------------------------------------------------


def log_injury(
    engine: Engine,
    *,
    today: date,
    injury_id: str | None = None,
    body_part: str | None = None,
    side: str | None = None,
    kind: str | None = None,
    title: str | None = None,
    when: date | None = None,
    pain: int | None = None,
    timing: str | None = None,
    affects_movement: bool | None = None,
    note_text: str | None = None,
    status: str | None = None,
    notes_text: str | None = None,
    pattern: dict[str, Any] | None = None,
    source_text: str | None = None,
    author: str = "user",
    advice: str | None = None,
    score_only: bool = False,
    sick_until: date | None = None,
) -> dict[str, Any]:
    """One call for everything about an injury, the way you would say it:

    - identify it by ``injury_id``, or by ``body_part`` + ``side``: the open (active or
      improving) injury there is used, otherwise a new one is started;
    - ``pain`` (0-10) with ``timing`` logs that day's worst pain (``when``, default today);
    - ``pattern`` (#328, optional, ``PATTERN_FIELDS``) says what the pain is like: the score
      at rest, during movements, during exercise (with its sport), after exercise, at night,
      how often, how long, its character, what provokes it and its course. ``pain`` is the
      day's maximum: without it, the highest pattern score is; it cannot be lower than one.
      Without ``timing`` it follows from the pattern. Unknown stays unknown, never 0;
    - ``status`` moves it along (``resolved`` sets the resolved date);
    - ``notes_text`` is added to its notes (diagnosis, physio advice, return-to-run steps);
    - ``source_text`` (#461) is the athlete's own words the entry came from, kept with it
      (a later one the same day is added below the first); ``author`` is who made the entry
      (``user`` or ``coach``); ``advice`` is the one line of what it means for training;
    - ``score_only`` (#959) changes the day's ``pain`` and leaves the rest of that day's entry
      (a pattern score above the new maximum becomes unknown);
    - closing an illness returns ``sick_until``, the last sick day before that; given back with
      the old ``status`` it undoes the days that closing added;
    - kind ``illness`` needs no body part: it is found by its title (a cold, a fever, ...),
      so the same illness is never started twice, and its days carry the ``sick`` tag.
    """
    author = _choice(author or "user", AUTHORS, "author")
    found_pattern = _pattern(pattern)
    said_timing = timing is not None
    if kind == "illness" or (injury_id and _kind_of(engine, injury_id) == "illness"):
        # An illness has no pain score: the course may be said without one.
        found_pattern = {k: v for k, v in found_pattern.items() if k == "course"}
        if found_pattern and pain is None:
            pain = 0
    if found_pattern:
        scores = [found_pattern[k] for k in PATTERN_SCORES if found_pattern.get(k) is not None]
        if pain is None and scores:
            pain = max(scores)
        elif pain is None:
            raise ValueError("give pain (0-10, the day's maximum) with the pattern")
        if scores and isinstance(pain, int) and pain < max(scores):
            raise Refusal(
                "pain is the day's maximum; it cannot be lower than a pattern score ({score})",
                score=max(scores),
            )
        timing = timing or _timing_from(found_pattern)
    when = when or today
    if when > today:
        raise ValueError("date is in the future")
    now = utc_now()
    with engine.begin() as conn:
        if injury_id:
            row = conn.execute(select(injury).where(injury.c.id == injury_id)).mappings().first()
            if not row:
                raise ValueError(f"no injury {injury_id!r}; see vibesynergy_injuries")
            row = dict(row)
        else:
            illness = kind == "illness"
            if illness:
                body_part, side = ILLNESS_PART, "none"
                title = (title or "").strip() or None
            if not body_part:
                raise ValueError("give injury_id, or body_part (and side) to find or start one")
            body_part = _choice(body_part, BODY_PARTS, "body_part")
            side = _choice(side or "none", SIDES, "side")
            match = [
                injury.c.body_part == body_part,
                injury.c.side == side,
                injury.c.status != "resolved",
            ]
            if illness:  # the same illness: an open one of that name (any, without a name)
                match = [injury.c.kind == "illness", injury.c.status != "resolved"]
                if title:
                    match.append(func.lower(injury.c.title) == title.lower())
            row = (
                conn.execute(select(injury).where(*match).order_by(injury.c.onset.desc()))
                .mappings()
                .first()
            )
            row = dict(row) if row else None
            if row is None:
                if status == "resolved":
                    raise ValueError(f"no open injury at {side} {body_part} to resolve")
                row = {
                    "id": new_id("inj"),
                    "subject_id": SUBJECT,
                    "body_part": body_part,
                    "side": side,
                    "kind": _choice(kind or "niggle", KINDS, "kind"),
                    "title": (title or _default_title(body_part, side, kind)).strip()[:200],
                    "onset": when,
                    "status": "active",
                    "resolved_on": None,
                    "notes": "",
                    "created_at": now,
                    "updated_at": now,
                }
                conn.execute(injury.insert().values(**row))

        changes: dict[str, Any] = {}
        if kind and row["kind"] != kind:
            changes["kind"] = _choice(kind, KINDS, "kind")
        if title and injury_id:
            changes["title"] = title.strip()[:200]
        if status:
            status = _choice(status, STATUSES, "status")
            changes["status"] = status
            changes["resolved_on"] = when if status == "resolved" else None
        if notes_text and notes_text.strip():
            entry = f"{when}: {_text(notes_text)}"
            changes["notes"] = f"{row['notes']}\n{entry}".strip()
        if changes:
            changes["updated_at"] = now
            conn.execute(update(injury).where(injury.c.id == row["id"]).values(**changes))

        entry_kind = changes.get("kind") or row["kind"]
        if entry_kind == "illness" and pain is None and (source_text or advice or not injury_id):
            pain = 0  # an illness has no pain score; 0 only holds the entry, it is never shown
        if pain is not None:
            if not isinstance(pain, int) or not 0 <= pain <= 10:
                raise ValueError("pain must be a whole number from 0 (none) to 10 (worst)")
            old = (
                conn.execute(
                    select(injury_log).where(
                        injury_log.c.injury_id == row["id"], injury_log.c.date == when
                    )
                )
                .mappings()
                .first()
            )
            words = _words(source_text)
            if old and old["source_text"] and words:
                words = f"{old['source_text']}\n{words}"
            values = {
                "pain": pain,
                "timing": _choice(timing or "rest", TIMINGS, "timing"),
                "affects_movement": bool(affects_movement),
                "note": _text(note_text) if note_text and note_text.strip() else None,
                "updated_at": now,
                "source_text": words or (old["source_text"] if old else None),
                "author": author,
                "advice": _advice(advice) or (old["advice"] if old else None),
                # A new entry for the day replaces the old one, pattern and all.
                **{name: found_pattern.get(name) for name in PATTERN_FIELDS},
            }
            # A tap on "better / same / worse" or a new score (#959) says only that.
            tap = score_only or (
                set(found_pattern) == {"course"}
                and not said_timing
                and affects_movement is None
                and not (note_text or "").strip()
                and not words
            )
            if old and tap:
                for name in ("timing", "affects_movement", "note", *PATTERN_FIELDS):
                    if name not in found_pattern:
                        values[name] = old[name]
                if affects_movement is not None:
                    values["affects_movement"] = affects_movement
                for name in PATTERN_SCORES:  # a part above the day's new maximum is unknown
                    if values[name] is not None and values[name] > pain:
                        values[name] = None
            elif tap and affects_movement is None and pain:
                # It does not say that moving is normal again: the warning of the latest entry
                # stays until an entry says so, or a day ended without pain.
                last = conn.execute(
                    select(injury_log.c.affects_movement, injury_log.c.pain)
                    .where(injury_log.c.injury_id == row["id"], injury_log.c.date < when)
                    .order_by(injury_log.c.date.desc())
                    .limit(1)
                ).first()
                values["affects_movement"] = bool(last and last.affects_movement and last.pain)
            conn.execute(
                insert(injury_log)
                .values(injury_id=row["id"], date=when, **values)
                .on_conflict_do_update(index_elements=["injury_id", "date"], set_=values)
            )
        elif not changes and injury_id:
            raise ValueError("nothing to change: give pain, status or notes_text")
    if (changes.get("kind") or row["kind"]) == "illness":
        before = _sick_until(engine, row["id"])
        _sick_days(engine, row["id"], sick_until or when)
        if status == "resolved" and before:
            return {**_injury_out(engine, row["id"], today), "sick_until": str(before)}
    return _injury_out(engine, row["id"], today)


def injuries(
    engine: Engine,
    today: date,
    *,
    include_resolved: bool = False,
    days: int = 42,
    tr: Translator = ENGLISH,
) -> list[dict[str, Any]]:
    """Injuries (open ones first, then recently resolved), each with its recent pain log and
    warnings. ``days`` is how much of the pain log to return."""
    query = select(injury.c.id).order_by(injury.c.onset.desc())
    if not include_resolved:
        query = query.where(injury.c.status != "resolved")
    with engine.connect() as conn:
        ids = list(conn.execute(query).scalars())
    method = injury_method.load(engine) if ids else None
    out = [_injury_out(engine, i, today, days=days, tr=tr, method=method) for i in ids]
    out.sort(key=lambda i: i["onset"], reverse=True)  # newest first,
    out.sort(key=lambda i: i["status"] == "resolved")  # open ones before resolved ones
    return out


def injury_flags(
    item: dict[str, Any],
    log: list[dict[str, Any]],
    earlier: list[dict[str, Any]],
    today: date,
    tr: Translator = ENGLISH,
) -> list[dict[str, str]]:
    """The fixed warning rules. ``log`` is the injury's pain log (oldest first); ``earlier``
    are other injuries at the same place."""
    flags: list[dict[str, str]] = []
    if item["status"] == "resolved":
        return flags
    latest = log[-1] if log else None
    if latest and latest["affects_movement"]:
        flags.append(
            {
                "level": "stop",
                "rule": "affects_movement",
                "message": tr(
                    "Pain changes how you move: stop training that hurts it and see a "
                    "physiotherapist or doctor."
                ),
            }
        )
    if latest and latest["pain"] > PAIN_FLAG_ABOVE:
        flags.append(
            {
                "level": "warn",
                "rule": "pain_above_3",
                "message": tr(
                    "Pain {n}/10 on {date} (above {limit}): avoid what provokes it until it "
                    "settles.",
                    n=latest["pain"],
                    date=format_user_date(date.fromisoformat(latest["date"])),
                    limit=PAIN_FLAG_ABOVE,
                ),
            }
        )
    if len(log) >= WORSENING_DAYS:
        last = log[-WORSENING_DAYS:]
        consecutive = all(
            date.fromisoformat(b["date"]) - date.fromisoformat(a["date"]) == timedelta(days=1)
            for a, b in pairwise(last)
        )
        rising = all(b["pain"] > a["pain"] for a, b in pairwise(last))
        if consecutive and rising:
            flags.append(
                {
                    "level": "warn",
                    "rule": "worsening",
                    "message": tr(
                        "Pain rose {n} days in a row ({values}): back off and consider getting "
                        "it checked.",
                        n=WORSENING_DAYS,
                        values=", ".join(str(e["pain"]) for e in last),
                    ),
                }
            )
    onset = date.fromisoformat(item["onset"])
    recent = [
        e
        for e in earlier
        if e["resolved_on"]
        and timedelta(0)
        <= onset - date.fromisoformat(e["resolved_on"])
        <= timedelta(days=RECURRENCE_DAYS)
    ]
    if recent:
        flags.append(
            {
                "level": "info",
                "rule": "recurring",
                "message": tr(
                    "Same place as {title} (resolved {date}): a returning complaint, worth "
                    "mentioning to a physiotherapist.",
                    title=repr(recent[0]["title"]),
                    date=format_user_date(date.fromisoformat(recent[0]["resolved_on"])),
                ),
            }
        )
    last_entry = date.fromisoformat(latest["date"]) if latest else onset
    if (today - last_entry).days > STALE_DAYS:
        flags.append(
            {
                "level": "info",
                "rule": "no_update",
                "message": tr(
                    "No pain logged for {n} days: log today's pain, or mark it improving or "
                    "resolved.",
                    n=(today - last_entry).days,
                ),
            }
        )
    return flags


# Notes written by coaches and agents (the old external coach, MCP clients) are working logs,
# not the athlete's diary. They stay stored; the diary leaves them out. ``ai`` is the source
# of notes an AI wrote before every app had its own ``client:<id>``; ``claude`` is that
# value's old name (migration 0052 renames the rows; a restored backup may still hold it).
AGENT_SOURCE = "ai"
_AGENT_SOURCES = (AGENT_SOURCE, "claude")


def own_words(item: dict[str, Any]) -> bool:
    source = str(item.get("source") or "")
    return not (source in _AGENT_SOURCES or source.startswith("client:"))


def day_journal(engine: Engine, when: date) -> dict[str, Any]:
    """The diary part of one day: notes, the check-in, and injuries open that day."""
    span = Window(when, when)
    open_that_day = []
    with engine.connect() as conn:
        rows = conn.execute(
            select(injury).where(
                injury.c.onset <= when,
                or_(injury.c.resolved_on.is_(None), injury.c.resolved_on >= when),
            )
        ).mappings()
        for r in rows:
            entry = (
                conn.execute(
                    select(
                        injury_log.c.pain, injury_log.c.timing, injury_log.c.affects_movement
                    ).where(and_(injury_log.c.injury_id == r["id"], injury_log.c.date == when))
                )
                .mappings()
                .first()
            )
            open_that_day.append(
                {
                    "id": r["id"],
                    "title": r["title"],
                    "body_part": r["body_part"],
                    "side": r["side"],
                    "pain": dict(entry) if entry else None,
                }
            )
    found = checkins(engine, span)
    return {
        "notes": [n for n in notes(engine, span) if own_words(n)],
        "checkin": found[0] if found else None,
        "injuries": open_that_day,
    }


def context(engine: Engine, when: date) -> dict[str, Any] | None:
    """What the diary says about a day, compactly (for explaining an unusual value): notes,
    the check-in and pain logged. None when the diary has nothing for that day."""
    day = day_journal(engine, when)
    out: dict[str, Any] = {}
    if day["notes"]:
        out["notes"] = [{"text": n["text"], "tags": n["tags"]} for n in day["notes"]]
    if day["checkin"]:
        out["checkin"] = {
            k: v
            for k, v in day["checkin"].items()
            if k in CHECKIN_FIELDS or k == "note" or (k == "sleep_incomplete" and v is not None)
        }
    pains = [
        {"injury": i["title"], "pain": i["pain"]["pain"]} for i in day["injuries"] if i["pain"]
    ]
    if pains:
        out["pain"] = pains
    return out or None


# Imported from activities ------------------------------------------------------------------

# Lines that start the automatic parts some tools append to Strava descriptions; the note
# keeps only what was written before them.
GENERATED_MARKERS = re.compile(
    r"^\s*-\s*(persoonlijke ai inzicht|ai insight|garmin stats|quote)\s*:"
    # VibeSynergy's own published block: "<*VibeSynergy*>" … "<* url - slogan *>", and the
    # earlier "[/*]" … "*/]".
    r"|^\s*\[/\*.*\]\s*$|^\s*\[VibeSynergy\]\s*$|^\s*<\*vibesynergy\*>\s*$",
    re.I | re.M,
)


# Descriptions written by apps rather than the user (music players and the like).
APP_TEXT = re.compile(
    r"perform\.fm|pr\.fm|recorded on perform|playlist synced|music powered by"
    # Zwift's own route and video texts, e.g. "🗺️ Col du Galibier, Lautaret in Video".
    r"|^\W*🗺|zwift video|\bin video$",
    re.I | re.M,
)


def personal_text(description: str | None) -> str | None:
    """The part of an activity description the user wrote (before generated blocks), or
    None when nothing personal is left."""
    if not description:
        return None
    match = GENERATED_MARKERS.search(description)
    text = (description[: match.start()] if match else description).strip()
    return text if text and not APP_TEXT.search(text) else None


def import_activity_notes(engine: Engine) -> int:
    """Notes from what was already entered with activities: the personal part of Strava
    descriptions (from the API or the account archive, which also has private notes). One
    note per source activity, updated in place on later imports; runs after every sync.

    Garmin's feel and effort (RPE) are no longer copied into the diary: the activity
    and the start page show them as RPE and Feel in the UI language, and MCP readers get
    them in ``effort`` (``vibesynergy_activity``, ``vibesynergy_activities``). Notes this import
    wrote from them earlier (source ``garmin``) are removed here, on the next run.
    """
    description = func.json_extract(activity.c.extra, "$.description")
    private = func.json_extract(activity.c.extra, "$.private_note")
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity.c.source,
                activity.c.source_id,
                activity.c.local_date,
                description,
                private,
                activity_link.c.group_id,
            )
            .select_from(
                activity.outerjoin(
                    activity_link,
                    (activity_link.c.source == activity.c.source)
                    & (activity_link.c.source_id == activity.c.source_id),
                )
            )
            .where(
                ((activity.c.source == "strava") & (description.is_not(None)))
                | (
                    (activity.c.source == "strava_export")
                    & ((description.is_not(None)) | (private.is_not(None)))
                )
            )
        ).all()
        existing = {
            (s, r): (i, t)
            for i, s, r, t in conn.execute(
                select(note.c.id, note.c.source, note.c.source_ref, note.c.text).where(
                    note.c.source.in_(["garmin", "strava"])
                )
            )
        }
    notes: dict[tuple[str, str], tuple[str | None, Any, str | None]] = {}  # key: text, day, group
    strava: dict[str, dict[str, Any]] = {}
    for source, source_id, day, desc, secret, group in rows:
        # One note per Strava activity, from the API's copy and the archive's: the API's
        # description when there is one, and the private note only the archive has.
        entry = strava.setdefault(source_id, {"api": False, "desc": None, "secret": None})
        if source == "strava":
            entry.update(api=True, desc=desc, day=day, group=group)
        else:
            if not entry["api"]:
                entry.update(desc=desc, day=day, group=group)
            entry["secret"] = secret
    for source_id, e in strava.items():
        private = f"Private note: {e['secret']}" if e["secret"] else None
        text = "\n\n".join(t for t in (personal_text(e["desc"]), private) if t)
        notes[("strava", source_id)] = (text or None, e["day"], e["group"])

    written = 0
    for (source, _ref), (note_id, _text_now) in existing.items():
        if source == "garmin":  # feel/effort notes from before
            delete_note(engine, note_id)
            written += 1
    for (source, source_id), (text, day, group) in notes.items():
        if not text:
            if (source, source_id) in existing:  # imported before the rules got stricter
                delete_note(engine, existing[(source, source_id)][0])
                written += 1
            continue
        if (source, source_id) in existing and existing[(source, source_id)][1] == _text(text):
            continue
        add_note(
            engine,
            text=text,
            start=day,
            activity_id=group,
            source=source,
            source_ref=source_id,
        )
        written += 1
    return written


# Helpers --------------------------------------------------------------------------------


def _injury_out(
    engine: Engine,
    injury_id: str,
    today: date,
    days: int = 42,
    tr: Translator = ENGLISH,
    method: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item = _rows(engine, select(injury).where(injury.c.id == injury_id))[0]
    item.pop("subject_id", None)
    log = _rows(
        engine,
        select(injury_log).where(injury_log.c.injury_id == injury_id).order_by(injury_log.c.date),
    )
    illness = item["kind"] == "illness"
    for e in log:
        e.pop("injury_id", None)
        e.pop("updated_at", None)
        for name in (*PATTERN_FIELDS, "source_text", "advice"):  # unknown is left out (#328)
            if e.get(name) is None:
                e.pop(name, None)
        if e.get("author") is None:
            e.pop("author", None)
    earlier = _rows(
        engine,
        select(injury.c.title, injury.c.resolved_on).where(
            injury.c.body_part == item["body_part"],
            injury.c.side == item["side"],
            injury.c.id != injury_id,
        ),
    )
    # An illness has no pain score (its entries hold a placeholder): no warnings from pain.
    item["flags"] = [] if illness else injury_flags(item, log, earlier, today, tr)
    item["status_line"] = _status_line(engine, item, log, today)
    cutoff = today - timedelta(days=days)
    item["pain_log"] = [e for e in log if date.fromisoformat(e["date"]) >= cutoff]
    if illness:
        for e in log:
            e["pain"] = None
    item["worst_pain"] = max((e["pain"] for e in log), default=None) if not illness else None
    item["latest_pain"] = log[-1]["pain"] if log and not illness else None
    # The latest entry with its pattern, and what the knowledge base says about this region
    # (#328): the safety floor assesses the complaint from these two.
    item["latest"] = dict(log[-1]) if log else None
    if method is None:
        method = injury_method.load(engine)
    item["injury_method"] = {
        "version": method.get("_version"),
        "max_pain": injury_method.max_pain(method),
        "region": injury_method.region(method, item["body_part"]),
        "resume": {
            lang: text
            for lang in ("en", "nl")
            if (text := injury_method.resume(method, lang)) is not None
        }
        or None,
    }
    return item


def _status_line(
    engine: Engine, item: dict[str, Any], log: list[dict[str, Any]], today: date
) -> dict[str, Any]:
    """The one status of a complaint for the Complaints page and the dashboard (#461):
    ``trend`` (better, same, worse or None when there is nothing to say), the latest ``score``
    (None for an illness or without an entry), ``since`` (the onset) and ``training``, what
    it means for training in one line: the coach's latest line, else the limits that came
    from this complaint. The trend is a signal read from the entries (the course of the
    latest one, else the last two scores); the coach says what to do about it."""
    illness = item["kind"] == "illness"
    trend = None
    if item["status"] != "resolved":
        latest = log[-1] if log else None
        course = latest.get("course") if latest else None
        if course:
            trend = {"better": "better", "stable": "same", "worse": "worse"}.get(course)
        elif len(log) >= 2 and not illness:
            before, now = log[-2]["pain"], log[-1]["pain"]
            trend = "better" if now < before else "worse" if now > before else "same"
        elif item["status"] == "improving":
            trend = "better"
    training = next((e["advice"] for e in reversed(log) if e.get("advice")), None)
    if training is None and item["status"] != "resolved":
        from vibesynergy.query import limits

        texts = [
            " ".join(str(r["text"]).split())
            for r in limits.active_rows(engine)
            if r.get("injury_id") == item["id"]
        ]
        training = "; ".join(texts) or None
    return {
        "trend": trend,
        "score": None if illness or not log else log[-1]["pain"],
        "since": item["onset"],
        "training": training,
    }


def entry_undo(engine: Engine, injury_id: str, when: date) -> dict[str, Any]:
    """Take one log entry back (#461): the day's entry goes. A complaint that has no other
    entry and was started that day is taken back with it. Returns what is left:
    ``{"removed": "entry"|"complaint"}``."""
    request_memo.forget()
    with engine.begin() as conn:
        row = conn.execute(select(injury).where(injury.c.id == injury_id)).mappings().first()
        if row is None:
            raise ValueError(f"no injury {injury_id!r}")
        gone = conn.execute(
            delete(injury_log).where(injury_log.c.injury_id == injury_id, injury_log.c.date == when)
        ).rowcount
        if not gone:
            raise ValueError("there is no entry on that day to take back")
        left = conn.execute(
            select(func.count()).select_from(injury_log).where(injury_log.c.injury_id == injury_id)
        ).scalar()
        removed = "entry"
        if not left and row["onset"] == when and not row["notes"]:
            conn.execute(delete(injury).where(injury.c.id == injury_id))
            removed = "complaint"
    if row["kind"] == "illness":
        if removed == "complaint":
            with engine.begin() as conn:
                conn.execute(
                    delete(note).where(note.c.source == "complaint", note.c.source_ref == injury_id)
                )
        else:
            # The illness stays: its sick days end at the latest entry that is left.
            with engine.connect() as conn:
                latest = conn.execute(
                    select(func.max(injury_log.c.date)).where(injury_log.c.injury_id == injury_id)
                ).scalar()
            _sick_days(engine, injury_id, latest or row["onset"])
    return {"removed": removed}


def entry_comment(engine: Engine, injury_id: str, when: date, text: str) -> None:
    """The athlete's comment on one log entry (#461): it replaces the entry's note."""
    with engine.begin() as conn:
        done = conn.execute(
            update(injury_log)
            .where(injury_log.c.injury_id == injury_id, injury_log.c.date == when)
            .values(note=_text(text), updated_at=utc_now())
        ).rowcount
    if not done:
        raise ValueError("there is no entry on that day to comment on")


def _pattern(pattern: dict[str, Any] | None) -> dict[str, Any]:
    """The checked pattern fields (#328); only the ones given. Unknown stays out."""
    if not pattern:
        return {}
    if not isinstance(pattern, dict):
        raise ValueError("the pattern is an object of named fields")
    unknown = sorted(set(pattern) - set(PATTERN_FIELDS))
    if unknown:
        raise ValueError(f"unknown pain field(s): {', '.join(unknown)}")
    out: dict[str, Any] = {}
    for name in PATTERN_SCORES:
        value = pattern.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10:
            raise ValueError(f"{name} must be a whole number from 0 (none) to 10 (worst)")
        out[name] = value
    sport = pattern.get("pain_exercise_sport")
    if sport is not None:
        text = str(sport).strip()[:40]
        if text:
            out["pain_exercise_sport"] = text
    night = pattern.get("pain_night")
    if night is not None:
        if not isinstance(night, bool):
            raise ValueError("pain_night is true or false (leave it out when unknown)")
        out["pain_night"] = night
    for name, allowed in (
        ("frequency", FREQUENCIES),
        ("duration", DURATIONS),
        ("course", COURSES),
    ):
        value = pattern.get(name)
        if value is not None and str(value).strip():
            out[name] = _choice(str(value).strip().lower(), allowed, name)
    character = pattern.get("character")
    if character is not None:
        items = [character] if isinstance(character, str) else list(character)
        chosen = []
        for value in items:
            found = _choice(str(value).strip().lower(), CHARACTERS, "character")
            if found not in chosen:
                chosen.append(found)
        if chosen:
            out["character"] = chosen
    provoking = pattern.get("provoking")
    if provoking is not None:
        items = [provoking] if isinstance(provoking, str) else list(provoking)
        words = []
        for value in items:
            text = " ".join(str(value).split())[:80]
            if text and text not in words:
                words.append(text)
        if len(words) > MAX_PROVOKING:
            raise Refusal("give at most {n} movements that bring the pain on", n=MAX_PROVOKING)
        if words:
            out["provoking"] = words
    return out


def _timing_from(pattern: dict[str, Any]) -> str:
    """The old one-word timing for an entry with a pattern: where its highest score is."""
    places = (
        ("pain_rest", "rest"),
        ("pain_exercise", "during"),
        ("pain_movement", "during"),
        ("pain_after", "after"),
    )
    known = [(pattern[name], when) for name, when in places if pattern.get(name) is not None]
    if not known:
        return "rest"
    top = max(score for score, _ in known)
    return next(when for score, when in known if score == top)


def _note_out(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in ("subject_id",)}


def _kind_of(engine: Engine, injury_id: str) -> str | None:
    with engine.connect() as conn:
        return conn.execute(select(injury.c.kind).where(injury.c.id == injury_id)).scalar()


def _words(text: str | None) -> str | None:
    """The athlete's own words kept with an entry: trimmed, as long as a message may be."""
    text = (text or "").strip()
    return text[:MAX_TEXT] or None


def _advice(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    return text[:300] or None


def _sick_until(engine: Engine, injury_id: str) -> date | None:
    """The last day of the illness's sick note, when it has one."""
    with engine.connect() as conn:
        return conn.execute(
            select(note.c.end_date).where(
                note.c.source == "complaint", note.c.source_ref == injury_id
            )
        ).scalar()


def _sick_days(engine: Engine, injury_id: str, when: date) -> None:
    """An illness keeps the ``sick`` tag (#461): one note covers its days, from the onset to
    the latest entry (or the day it healed), so baselines and the advice skip them."""
    with engine.connect() as conn:
        row = conn.execute(select(injury).where(injury.c.id == injury_id)).mappings().one()
    last = row["resolved_on"] or max(when, row["onset"])
    add_note(
        engine,
        text=row["title"],
        start=row["onset"],
        end=last,
        tags=["sick"],
        source="complaint",
        source_ref=injury_id,
    )


def _default_title(body_part: str, side: str, kind: str | None = None) -> str:
    if kind == "illness":
        return "Ill"
    part = body_part.replace("_", " ")
    return part.capitalize() if side == "none" else f"{side.capitalize()} {part}"


def _text(text: str | None) -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("text is empty")
    if len(text) > MAX_TEXT:
        raise Refusal("text is longer than {n} characters", n=MAX_TEXT)
    return text


def _tags(tags: list[str] | None) -> list[str]:
    out: list[str] = []
    for t in tags or []:
        t = t.strip().lower().replace(" ", "_")
        if t and t not in out:
            out.append(t[:40])
    return out[:20]


def _choice(value: str, allowed: list[str], name: str) -> str:
    v = value.strip().lower().replace(" ", "_").replace("-", "_")
    if v not in allowed:
        raise ValueError(f"{name} must be one of: {', '.join(allowed)}")
    return v


def _rows(engine: Engine, query) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [
            {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r._mapping.items()}
            for r in conn.execute(query)
        ]
