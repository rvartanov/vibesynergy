"""Your own diary: notes, the morning check-in and the injury log (phase 6).

Everything here is entered by you, so every write validates its input and raises
``ValueError`` with a message written for the person (or the AI) that entered it. The
warnings on injuries are fixed rules, not a diagnosis: they say when to back off and when to
see someone, never what the problem is.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import Window, utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.i18n import ENGLISH, Translator
from vibesynergy.query import injury_method
from vibesynergy.store.schema import (
    activity,
    activity_link,
    activity_unified,
    checkin,
    injury,
    injury_log,
    injury_span,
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
KINDS = ["niggle", "pain", "injury"]
STATUSES = ["active", "improving", "resolved"]
TIMINGS = ["during", "after", "morning", "rest"]
# The pattern of a pain entry (#328), all optional: unknown stays None, never 0.
FREQUENCIES = ["intermittent", "frequent", "continuous"]
DURATIONS = ["seconds", "minutes", "hours", "persistent"]
CHARACTERS = ["sharp", "dull", "burning", "radiating", "electric"]
COURSES = ["better", "stable", "worse"]
# Part two (#328). Night pain: ``positional`` only when lying on the area and it eases when
# changing position; ``wakes`` wakes you whatever the position; ``constant`` is there all
# night. Only positional night pain may still be scoped.
NIGHT_KINDS = ["positional", "wakes", "constant"]
PATTERN_SCORES = ("pain_rest", "pain_movement", "pain_exercise", "pain_after")
PATTERN_FIELDS = (
    *PATTERN_SCORES,
    "pain_exercise_sport",
    "pain_night",
    "pain_night_kind",
    "frequency",
    "duration",
    "character",
    "provoking",
    "functional",
    "course",
)
MAX_PROVOKING = 10
# A professional's assessment of a complaint (#328): who, and the verdict. ``train``: keep
# training; ``avoid``: keep training but avoid the movements named in the advice; ``rest``.
ASSESSORS = ["physiotherapist", "doctor"]
VERDICTS = ["train", "avoid", "rest"]
ASSESSMENT_FIELDS = ("by", "on", "verdict", "advice")
# ``assessed_verdict = "none"`` ends an assessment (a ``rest`` verdict rests until then).
END_VERDICT = "none"
# The proposal tool for an assessment from an advisory AI coach (#328): it loosens rules.
ASSESSMENT_TOOL = "vibesynergy_injury_assessment"
MAX_ADVICE = 1000
# How exact a start date is (#328): a retrospective entry says "about that month".
PRECISIONS = ["day", "week", "month"]
SPAN_FIELDS = ("start", "precision", "end", "pain_low", "pain_high", "note")

# Warning rules (see injury_flags).
PAIN_FLAG_ABOVE = 3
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


def edit_note(
    engine: Engine,
    note_id: str,
    *,
    text: str | None = None,
    tags: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> dict[str, Any]:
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
        conn.execute(update(note).where(note.c.id == note_id).values(**values))
    return get_note(engine, note_id)


def delete_note(engine: Engine, note_id: str) -> None:
    get_note(engine, note_id)
    with engine.begin() as conn:
        conn.execute(delete(note).where(note.c.id == note_id))


def get_note(engine: Engine, note_id: str) -> dict[str, Any]:
    rows = _rows(engine, select(note).where(note.c.id == note_id))
    if not rows:
        raise ValueError(f"no note {note_id!r}")
    return _note_out(rows[0])


def notes(engine: Engine, window: Window, tag: str | None = None) -> list[dict[str, Any]]:
    """Notes that overlap the window (a trip that started earlier counts), oldest first."""
    rows = _rows(
        engine,
        select(note)
        .where(note.c.start_date <= window.end, note.c.end_date >= window.start)
        .order_by(note.c.start_date, note.c.created_at),
    )
    out = [_note_out(r) for r in rows]
    if tag:
        wanted = tag.strip().lower()
        out = [n for n in out if wanted in n["tags"]]
    return _with_activity(engine, out)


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
    wanted = {t.lower() for t in tags}
    days: set[date] = set()
    for n in notes(engine, window):
        if wanted & set(n["tags"]):
            d = max(date.fromisoformat(n["start_date"]), window.start)
            last = min(date.fromisoformat(n["end_date"]), window.end)
            while d <= last:
                days.add(d)
                d += timedelta(days=1)
    return days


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


def checkins(engine: Engine, window: Window) -> list[dict[str, Any]]:
    rows = _rows(
        engine,
        select(checkin)
        .where(checkin.c.date.between(window.start, window.end))
        .order_by(checkin.c.date),
    )
    return [{k: v for k, v in r.items() if k not in ("subject_id",)} for r in rows]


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
    onset_precision: str | None = None,
    assessment: dict[str, Any] | None = None,
    span: dict[str, Any] | None = None,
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
    - ``onset_precision`` (#328): how exact the start is (``day``, ``week``, ``month``);
    - ``assessment`` (#328, ``ASSESSMENT_FIELDS``): a physiotherapist or doctor assessed it,
      on a date, with a verdict (``train``, ``avoid``, ``rest``) and the advice in words;
    - ``span`` (#328, ``SPAN_FIELDS``): a retrospective period, a range of scores since an
      approximate start ("between 3 and 6 since about October"), without exact dates or
      daily scores. A new complaint started by a span takes its start as the onset.
    """
    found_pattern = _pattern(pattern)
    found_span = _span(span, today)
    found_assessment = _assessment(assessment, today)
    if onset_precision is not None:
        onset_precision = _choice(onset_precision, PRECISIONS, "onset_precision")
    if found_pattern:
        scores = [found_pattern[k] for k in PATTERN_SCORES if found_pattern.get(k) is not None]
        if pain is None and scores:
            pain = max(scores)
        elif pain is None:
            raise ValueError("give pain (0-10, the day's maximum) with the pattern")
        if scores and isinstance(pain, int) and pain < max(scores):
            raise ValueError(
                f"pain is the day's maximum; it cannot be lower than a pattern score "
                f"({max(scores)})"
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
            if not body_part:
                raise ValueError("give injury_id, or body_part (and side) to find or start one")
            body_part = _choice(body_part, BODY_PARTS, "body_part")
            side = _choice(side or "none", SIDES, "side")
            row = (
                conn.execute(
                    select(injury)
                    .where(
                        injury.c.body_part == body_part,
                        injury.c.side == side,
                        injury.c.status != "resolved",
                    )
                    .order_by(injury.c.onset.desc())
                )
                .mappings()
                .first()
            )
            row = dict(row) if row else None
            if row is None:
                if status == "resolved":
                    raise ValueError(f"no open injury at {side} {body_part} to resolve")
                onset, precision = when, onset_precision
                if found_span and found_span["start"] <= when:
                    # With a retrospective period: it began about then.
                    onset, precision = found_span["start"], found_span["start_precision"]
                row = {
                    "id": new_id("inj"),
                    "subject_id": SUBJECT,
                    "body_part": body_part,
                    "side": side,
                    "kind": _choice(kind or "niggle", KINDS, "kind"),
                    "title": (title or _default_title(body_part, side)).strip()[:200],
                    "onset": onset,
                    "status": "active",
                    "resolved_on": None,
                    "notes": "",
                    "created_at": now,
                    "updated_at": now,
                    "onset_precision": None if precision == "day" else precision,
                }
                conn.execute(injury.insert().values(**row))
                onset_precision = None  # used for the new complaint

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
        if onset_precision is not None:
            changes["onset_precision"] = None if onset_precision == "day" else onset_precision
        if found_assessment is not None:
            changes.update({f"assessed_{k}": v for k, v in found_assessment.items()})
        if found_span:
            conn.execute(
                injury_span.insert().values(injury_id=row["id"], created_at=now, **found_span)
            )
            # A new period is new information: the injury's fingerprint moves (reassessment).
            changes["updated_at"] = now
        if changes:
            changes["updated_at"] = now
            conn.execute(update(injury).where(injury.c.id == row["id"]).values(**changes))

        if pain is not None:
            if not isinstance(pain, int) or not 0 <= pain <= 10:
                raise ValueError("pain must be a whole number from 0 (none) to 10 (worst)")
            values = {
                "pain": pain,
                "timing": _choice(timing or "rest", TIMINGS, "timing"),
                "affects_movement": bool(affects_movement),
                "note": _text(note_text) if note_text and note_text.strip() else None,
                "updated_at": now,
                # A new entry for the day replaces the old one, pattern and all.
                **{name: found_pattern.get(name) for name in PATTERN_FIELDS},
            }
            conn.execute(
                insert(injury_log)
                .values(injury_id=row["id"], date=when, **values)
                .on_conflict_do_update(index_elements=["injury_id", "date"], set_=values)
            )
        elif not changes and injury_id:
            raise ValueError("nothing to change: give pain, status, notes_text, assessment or span")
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
    # VibeSynergy's own published block ("[/*]" … "[Generated with VibeSynergy */]").
    r"|^\s*\[/\*.*\]\s*$|^\s*\[VibeSynergy\]\s*$",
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


def describe_assessment(engine: Engine, arguments: dict[str, Any]) -> dict[str, Any]:
    """What a proposed assessment would record (#328), for Waiting for you; checked now."""
    found = _assessment(_assessment_args(arguments), date.today())
    rows = _rows(engine, select(injury.c.title).where(injury.c.id == arguments.get("injury_id")))
    if not rows:
        raise ValueError(f"no injury {arguments.get('injury_id')!r}; see vibesynergy_injuries")
    return {
        "action": "injury_assessment",
        "injury_id": arguments["injury_id"],
        "title": rows[0]["title"],
        "verdict": (found or {}).get("verdict") or END_VERDICT,
        "by": (found or {}).get("by"),
    }


def apply_assessment(engine: Engine, arguments: dict[str, Any], *, today: date) -> dict:
    """Record (or end) a professional's assessment: an approved proposal or a write that
    may go at once (#328)."""
    out = log_injury(
        engine,
        today=today,
        injury_id=str(arguments.get("injury_id") or ""),
        assessment=_assessment_args(arguments),
    )
    return {**out, "version": None}


def _assessment_args(arguments: dict[str, Any]) -> dict[str, Any]:
    return {k: arguments[k] for k in ASSESSMENT_FIELDS if arguments.get(k) not in (None, "")}


def injury_extras(values: dict[str, Any]) -> dict[str, Any]:
    """The flat part-two fields (#328) of a portal or MCP call as ``log_injury`` arguments:
    ``assessed_*`` → ``assessment``, ``period_*`` → ``span``, and ``onset_precision``. Only
    what was given; an empty value is left out."""

    def given(prefix: str) -> dict[str, Any]:
        return {
            k[len(prefix) :]: v
            for k, v in values.items()
            if k.startswith(prefix) and v is not None and v != ""
        }

    span = given("period_")
    out: dict[str, Any] = {}
    if values.get("onset_precision"):
        out["onset_precision"] = values["onset_precision"]
    if assessed := given("assessed_"):
        out["assessment"] = assessed
    if span:
        out["span"] = span
    return out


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
    written = max((str(e["updated_at"]) for e in log), default=None)
    for e in log:
        e.pop("injury_id", None)
        e.pop("updated_at", None)
        for name in PATTERN_FIELDS:  # unknown is left out, never shown as 0 (#328)
            if e.get(name) is None:
                e.pop(name, None)
    earlier = _rows(
        engine,
        select(injury.c.title, injury.c.resolved_on).where(
            injury.c.body_part == item["body_part"],
            injury.c.side == item["side"],
            injury.c.id != injury_id,
        ),
    )
    item["flags"] = injury_flags(item, log, earlier, today, tr)
    # Part two (#328): the professional's assessment, the retrospective periods, and the
    # open period that is today's newest information (no pain entry since it was told).
    item["assessment"] = _assessment_out(item)
    spans = _rows(
        engine,
        select(injury_span)
        .where(injury_span.c.injury_id == injury_id)
        .order_by(injury_span.c.start, injury_span.c.id),
    )
    for found in spans:
        found.pop("injury_id", None)
        if found.get("pain_low") is None:
            found.pop("pain_low", None)
    item["spans"] = spans
    item["span_now"] = _span_now(spans, written, item["status"])
    cutoff = today - timedelta(days=days)
    item["pain_log"] = [e for e in log if date.fromisoformat(e["date"]) >= cutoff]
    item["worst_pain"] = max((e["pain"] for e in log), default=None)
    item["latest_pain"] = log[-1]["pain"] if log else None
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
    night_kind = pattern.get("pain_night_kind")
    if night_kind is not None and str(night_kind).strip():
        if night is False:
            raise ValueError("pain_night_kind goes with pain at night (pain_night true)")
        out["pain_night_kind"] = _choice(str(night_kind), NIGHT_KINDS, "pain_night_kind")
        out["pain_night"] = True  # a kind of night pain is night pain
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
            raise ValueError(f"provoking has at most {MAX_PROVOKING} movements")
        if words:
            out["provoking"] = words
    functional = pattern.get("functional")
    if functional is not None:
        items = [functional] if isinstance(functional, str) else list(functional)
        words = []
        for value in items:
            text = " ".join(str(value).split())[:80]
            if text and text not in words:
                words.append(text)
        if len(words) > MAX_PROVOKING:
            raise ValueError(f"functional has at most {MAX_PROVOKING} limits")
        if words:
            out["functional"] = words
    return out


def _day(value: Any, name: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ValueError(f"{name} is a date (YYYY-MM-DD)") from exc


def _score(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10:
        raise ValueError(f"{name} must be a whole number from 0 (none) to 10 (worst)")
    return value


def _span(span: dict[str, Any] | None, today: date) -> dict[str, Any] | None:
    """A checked retrospective period (#328), or None. ``start`` is a date (YYYY-MM-DD) or a
    month (YYYY-MM, then its precision is a month); ``end`` empty means it still goes on;
    ``pain_high`` is needed, ``pain_low`` optional. Nothing is spread over days."""
    if not span:
        return None
    if not isinstance(span, dict):
        raise ValueError("the period is an object of named fields")
    unknown = sorted(set(span) - set(SPAN_FIELDS))
    if unknown:
        raise ValueError(f"unknown period field(s): {', '.join(unknown)}")
    raw = str(span.get("start") or "").strip()
    precision = span.get("precision")
    if re.fullmatch(r"\d{4}-\d{2}", raw):
        start, precision = _day(f"{raw}-01", "start"), precision or "month"
    elif raw:
        start = _day(raw, "start")
    else:
        raise ValueError("give the period's start (YYYY-MM-DD, or YYYY-MM for about a month)")
    precision = _choice(str(precision or "day"), PRECISIONS, "precision")
    end = _day(span["end"], "end") if span.get("end") else None
    if start > today or (end is not None and end > today):
        raise ValueError("a period is in the past: its dates cannot be in the future")
    if end is not None and end < start:
        raise ValueError("the period ends before it starts")
    if span.get("pain_high") is None:
        raise ValueError("give pain_high: the highest score in the period (0-10)")
    high = _score(span["pain_high"], "pain_high")
    low = None if span.get("pain_low") is None else _score(span["pain_low"], "pain_low")
    if low is not None and low > high:
        raise ValueError("pain_low cannot be higher than pain_high")
    said = str(span.get("note") or "").strip()
    note_text = _text(said)[:500] if said else None
    return {
        "start": start,
        "start_precision": precision,
        "end": end,
        "pain_low": low,
        "pain_high": high,
        "note": note_text,
    }


def _assessment(assessment: dict[str, Any] | None, today: date) -> dict[str, Any] | None:
    """A checked professional assessment (#328), or None. Needs who and the verdict."""
    if not assessment:
        return None
    if not isinstance(assessment, dict):
        raise ValueError("the assessment is an object of named fields")
    unknown = sorted(set(assessment) - set(ASSESSMENT_FIELDS))
    if unknown:
        raise ValueError(f"unknown assessment field(s): {', '.join(unknown)}")
    if str(assessment.get("verdict") or "").strip().lower() == END_VERDICT:
        # The verdict is changed or ended: the complaint has no assessment any more.
        return dict.fromkeys(ASSESSMENT_FIELDS)
    if not assessment.get("by") or not assessment.get("verdict"):
        raise ValueError("an assessment needs by (physiotherapist or doctor) and verdict")
    on = _day(assessment["on"], "on") if assessment.get("on") else today
    if on > today:
        raise ValueError("the assessment date is in the future")
    advice = str(assessment.get("advice") or "").strip()
    return {
        "by": _choice(str(assessment["by"]), ASSESSORS, "by"),
        "on": on,
        "verdict": _choice(str(assessment["verdict"]), VERDICTS, "verdict"),
        "advice": _text(advice)[:MAX_ADVICE] if advice else None,
    }


def _assessment_out(item: dict[str, Any]) -> dict[str, Any] | None:
    """The assessment columns of an injury row as one object (popped from the row)."""
    found = {k: item.pop(f"assessed_{k}", None) for k in ASSESSMENT_FIELDS}
    if not found["by"] or not found["verdict"]:
        return None
    return {k: v for k, v in found.items() if v is not None}


def _span_now(
    spans: list[dict[str, Any]], written: str | None, status: str
) -> dict[str, Any] | None:
    """The open period (no end) when it is the newest information about today: no pain was
    written since it was told (``written``: when the pain log last changed). Its highest
    score then stands for today, its pattern unknown."""
    if status == "resolved":
        return None
    open_spans = [s for s in spans if not s.get("end")]
    if not open_spans:
        return None
    newest = max(open_spans, key=lambda s: (str(s["created_at"]), s["id"]))
    if written is not None and written >= str(newest["created_at"]):
        return None
    return newest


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


def _default_title(body_part: str, side: str) -> str:
    part = body_part.replace("_", " ")
    return part.capitalize() if side == "none" else f"{side.capitalize()} {part}"


def _text(text: str | None) -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("text is empty")
    if len(text) > MAX_TEXT:
        raise ValueError(f"text is longer than {MAX_TEXT} characters")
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
