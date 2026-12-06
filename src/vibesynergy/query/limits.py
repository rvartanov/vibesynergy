"""Limits (#332): lasting conditions the athlete trains around, next to the complaints.

A **complaint** (``journal``, the injury log) starts, is followed and ends. A **limit** is a
condition you train around: it does not heal on a schedule, it sets rules for what you do
("no jumping while the knee is sore", "no overhead pressing for now"). Some are lasting,
some for a period, some are a preference.

**One free text is the source.** The athlete writes a limit as a request in his own words, in
the portal or through an AI app (MCP). VibeSynergy derives what it can act on, the
**reading**: the sports it pauses, the exercises it leaves out (``exclude``) or takes care
with (``adjust``), until when (``until``), a review date, and whether it was advised (by a
physiotherapist or doctor) or is the athlete's own preference. The reading is shown under
the text ("Understood as …") and is a cache: a new wording reads it again, and the AI coach
may correct it (``vibesynergy_limit_change`` with ``reading``). Who made the reading is kept
(``read_by``: ``parser`` or ``ai``).

**The derivation** is a small deterministic parser (``parse``) for the obvious cases, in
English and Dutch: exercise words that match the workout method's Garmin exercise codes
(``SQUAT``, ``PLYO``, ``SHOULDER_PRESS``, …), the plan's sports, "until <date>", "for <n>
weeks", "end of <month>", and whether a physiotherapist or doctor advised it. VibeSynergy
has no server-side model call outside the AI coach's own runs, so the AI coach fills or
corrects the reading over MCP; with the AI coach's replan on, a limit change is the cause
of a run that sees the limit and its reading. Without AI, the text is shown to the athlete
and the coach as it is, and what the parser read is what the plan builder applies.

**History.** Every change is a row in ``athlete_limit_change``: the old and new text and
reading, who (``portal``, ``client:<id>``, ``cli``, ``coach-runner``), when and the plan
revision it caused. Ending a limit keeps it, as ended; nothing is deleted.

**The plan.** The workout library leaves out an excluded exercise and names the limit in the
workout (``filter_exercises``, ``workout_library.render``); the season builder leaves out
the sessions of a paused sport for the limit's period (``apply_week``); a change to a limit
goes through the normal revision path (``plan_changes.follow``): one revision with its
cause, notice, undo and comments. Past sessions never change.

The words the parser knows are vocabulary (how people say an exercise or a sport), not
coaching values: which exercises a method holds, and its sets and loads, stay in the
knowledge base.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.i18n import ENGLISH, Translator
from vibesynergy.store.schema import athlete_limit, athlete_limit_change

SUBJECT = 1
ACTIVE, ENDED = "active", "ended"
PARSER, AI = "parser", "ai"
# The plan's sport families a limit can pause (``plan.family`` and the builder's sports).
SPORTS = ("run", "ride", "swim", "strength", "mobility", "core")
EXCLUDE, ADJUST = "exclude", "adjust"
KINDS = ("advised", "preference")
MAX_TEXT = 1000
MAX_EXERCISES = 24
MAX_NOTE = 500
# The line a workout gets when a limit changed it ("Adjusted for your limit …"); ``MARKERS``
# finds it again in a stored workout (both languages), so a later change of the limit
# rebuilds that workout too.
MARKERS = re.compile(r"^(Adjusted for your limit|Aangepast voor je beperking)\b", re.MULTILINE)

SPORT_LABELS = {
    "run": "runs",
    "ride": "rides",
    "swim": "swims",
    "strength": "strength sessions",
    "mobility": "mobility sessions",
    "core": "core sessions",
}

# --- the parser's vocabulary -----------------------------------------------------------------

# (words, Garmin exercise code or category, the label shown). A category (``SQUAT``) matches
# every exercise in it; a code (``SQUAT/GOBLET_SQUAT``) only that one, and the more
# specific one wins ("no squats, goblet squats light" keeps the goblet squat with care).
_EXERCISES: tuple[tuple[str, str, str], ...] = (
    (
        r"romanian deadlifts?|roemeense deadlifts?|\brdls?\b",
        "DEADLIFT/ROMANIAN_DEADLIFT",
        "Romanian deadlift",
    ),
    (r"deadlifts?", "DEADLIFT", "deadlifts"),
    (r"leg curls?|hamstring curls?", "LEG_CURL", "leg curls"),
    (r"\bcurls?\b", "CURL", "curls"),
    (
        r"\bjump\w*|\bplyo\w*|\bspring(en|t|oefening\w*)\b|\bsprong\w*|\bhop(s|ping)?\b|\bhuppel\w*",
        "PLYO",
        "jumping",
    ),
    (
        r"overhead|boven (het|je) hoofd|shoulder press\w*|schouderdruk\w*|military press",
        "SHOULDER_PRESS",
        "overhead pressing",
    ),
    (r"bench press\w*|bankdruk\w*", "BENCH_PRESS", "bench press"),
    (r"push[- ]?ups?|opdruk\w*", "PUSH_UP", "push-ups"),
    (r"pull[- ]?ups?|chin[- ]?ups?|optrek\w*|lat pulldowns?", "PULL_UP", "pull-ups"),
    (r"lunges?|\buitval\w*|split squats?", "LUNGE", "lunges"),
    (r"squat\w*|\bhurk\w*|kniebuig\w*", "SQUAT", "squats"),
    (r"hip thrusts?|heupbrug\w*|glute bridges?|\bbridges?\b", "HIP_RAISE", "hip raises"),
    (r"calf raises?|kuitheff\w*", "CALF_RAISE", "calf raises"),
    (r"\bplanks?\b|\bplanken\b", "PLANK", "planks"),
    (r"crunch\w*|buikspier\w*", "CRUNCH", "crunches"),
    (r"sit[- ]?ups?", "SIT_UP", "sit-ups"),
    (r"leg raises?|knee raises?|beenheff\w*|knieheff\w*", "LEG_RAISE", "leg raises"),
    (r"\brows?\b|\broeitrek\w*", "ROW", "rows"),
    (r"olympic lifts?|power cleans?|snatch\w*", "OLYMPIC_LIFT", "Olympic lifts"),
    (r"farmer'?s? (walk|carr\w*)|\bcarr(y|ies)\b", "CARRY", "carries"),
    (r"lateral raises?|zijwaarts heffen", "LATERAL_RAISE", "lateral raises"),
)
_SPORTS: tuple[tuple[str, str], ...] = (
    (r"\b(running|runs?|hardlop\w*|hardloop\w*|jogg\w*)\b", "run"),
    (r"\b(cycling|bik(e|es|ing)|rides?|riding|fietsen|fietst\w*|wielren\w*)\b", "ride"),
    (r"\b(swim\w*|zwem\w*)\b", "swim"),
    (r"\b(strength( training)?|krachttrain\w*|kracht|weights?|gym)\b", "strength"),
    (r"\b(mobility|mobiliteit|yoga|stretch\w*)\b", "mobility"),
    (r"\b(core|romp\w*|stabiliteit\w*)\b", "core"),
)
# Words that say "not this", and words that say "this, with care".
_NO = re.compile(
    r"\b(no|not|never|avoid\w*|without|skip|stop\w*|don'?t|do not|geen|niet|nooit|"
    r"vermijd\w*|zonder|overslaan)\b"
)
_CARE = re.compile(
    r"\b(only|max\w*|at most|up to|light\w*|less|careful\w*|alleen|hooguit|slechts|"
    r"licht\w*|minder|voorzichtig\w*|half|halve|heavy|zwaar\w*|tot (knie|heup|borst)\w*)\b"
)
# A sport named with one of these is about a kind of training (trail, intervals), not the
# sport as a whole: the AI coach reads it, the builder pauses nothing.
_KIND_OF = re.compile(
    r"\b(trail\w*|track|baan|hill\w*|heuvel\w*|interval\w*|tempo|speed|snel\w*|intens\w*|"
    r"hard|long|lange?|race\w*|wedstrijd\w*|outdoor|buiten|open water|road)\b"
)
_ADVISED = re.compile(
    r"\b(physio\w*|fysio\w*|doctor|dokter|arts|huisarts|specialist|orthop\w*|advi[sc]\w*|"
    r"geadviseerd|voorgeschreven|prescribed)\b"
)
_PREFERENCE = re.compile(r"\b(prefer\w*|rather|liever|voorkeur|i'?d like|zin)\b")
_FOR_NOW = re.compile(r"\b(for now|for the time being|for a while|voorlopig|tijdelijk|even niet)\b")
_UNTIL = r"(?:until|till|til|through|up to and including|tot en met|t/m|tot)"
_REVIEW = (
    r"(?:review(?:ed)?(?: it)?(?: on| at)?|check(?:ed)? again(?: on)?|herzien(?: op)?|"
    r"evalueren(?: op)?|opnieuw bekijken(?: op)?)"
)
_MONTHS = {
    **{m.lower(): i for i, m in enumerate(calendar.month_name) if m},
    **{m.lower(): i for i, m in enumerate(calendar.month_abbr) if m},
    "januari": 1,
    "februari": 2,
    "maart": 3,
    "mrt": 3,
    "mei": 5,
    "juni": 6,
    "juli": 7,
    "augustus": 8,
    "okt": 10,
    "oktober": 10,
}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_NUMBERS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "eight": 8,
    "ten": 10,
    "twelve": 12,
    "een": 1,
    "één": 1,
    "twee": 2,
    "drie": 3,
    "vier": 4,
    "vijf": 5,
    "zes": 6,
    "acht": 8,
    "tien": 10,
    "twaalf": 12,
}
_UNITS = {
    "day": 1,
    "days": 1,
    "dag": 1,
    "dagen": 1,
    "week": 7,
    "weeks": 7,
    "weken": 7,
    "month": 30,
    "months": 30,
    "maand": 30,
    "maanden": 30,
}
_DURATION = re.compile(
    r"\b(?:for|voor|nog|during|gedurende)\s+(?:the next\s+|de komende\s+|another\s+)?"
    r"(\d{1,2}|" + "|".join(_NUMBERS) + r")\s+(" + "|".join(_UNITS) + r")\b"
)


def _clauses(text: str) -> list[str]:
    """The text cut where a new thought starts: a full stop, comma, semicolon or line, and
    "but" or "maar" ("and" joins: "no squats and lunges" is one thought)."""
    parts = re.split(r"[;,\n]|\.(?:\s|$)|\b(?:but|maar)\b", text.casefold())
    return [p.strip() for p in parts if p and p.strip()]


def _year_for(month: int, day: int, today: date, year: int | None) -> date | None:
    try:
        if year is not None:
            return date(year if year > 99 else 2000 + year, month, day)
        found = date(today.year, month, day)
        return found if found >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


def _month_end(month: int, today: date) -> date:
    year = today.year if month >= today.month else today.year + 1
    return date(year, month, calendar.monthrange(year, month)[1])


def _date_after(words: str, text: str, today: date) -> date | None:
    """The date right after ``words`` in ``text``: ISO, 31-1(-2027), 31 january (2027),
    january 31, or the end of a month."""
    head = rf"{words}\s+(?:the\s+|de\s+)?"
    found = re.search(head + r"(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if found:
        try:
            return date(int(found[1]), int(found[2]), int(found[3]))
        except ValueError:
            return None
    found = re.search(head + r"(\d{1,2})[-/](\d{1,2})(?:[-/](\d{2,4}))?\b", text)
    if found:
        year = int(found[3]) if found[3] else None
        return _year_for(int(found[2]), int(found[1]), today, year)
    found = re.search(
        head + r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r"(?:\s+(\d{4}))?", text
    )
    if found:
        year = int(found[3]) if found[3] else None
        return _year_for(_MONTHS[found[2]], int(found[1]), today, year)
    found = re.search(head + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", text)
    if found:
        year = int(found[3]) if found[3] else None
        return _year_for(_MONTHS[found[1]], int(found[2]), today, year)
    found = re.search(head + r"(?:end of|the end of|eind(?:e)?(?: van)?)\s+" + _MONTH, text)
    if found:
        return _month_end(_MONTHS[found[1]], today)
    return None


def parse(text: str, today: date) -> dict[str, Any]:
    """What the plan can act on in the athlete's words: the obvious cases only. Anything it
    does not recognise is left for the AI coach (and shown as the athlete wrote it)."""
    folded = " ".join(text.casefold().split())
    exercises: dict[str, dict[str, Any]] = {}
    sports: list[str] = []
    for clause in _clauses(text):
        no = bool(_NO.search(clause))
        care = bool(_CARE.search(clause))
        named = False
        taken: list[tuple[int, int]] = []
        for words, code, label in _EXERCISES:
            for found in re.finditer(words, clause):
                if any(s <= found.start() < e for s, e in taken):
                    continue  # "split squat" already took this "squat"
                taken.append(found.span())
                named = True
                action = ADJUST if care or not no else EXCLUDE
                known = exercises.get(code)
                # The stricter reading wins when an exercise is named twice.
                if known is None or action == EXCLUDE:
                    exercises[code] = {"code": code, "label": label, "action": action}
                break
        if named or not no or care or _KIND_OF.search(clause):
            continue
        for words, sport in _SPORTS:
            if re.search(words, clause) and sport not in sports:
                sports.append(sport)
    until = _date_after(_UNTIL, folded, today)
    if until is None:
        found = _DURATION.search(folded)
        if found:
            amount = found[1]
            n = int(amount) if amount.isdigit() else _NUMBERS[amount]
            until = today + timedelta(days=n * _UNITS[found[2]])
    review = _date_after(_REVIEW, folded, today)
    kind = "advised" if _ADVISED.search(folded) else None
    if kind is None and _PREFERENCE.search(folded):
        kind = "preference"
    return check_reading(
        {
            "sports": sports,
            "exercises": list(exercises.values()),
            "until": until.isoformat() if until and until >= today else None,
            "review_on": review.isoformat() if review and review >= today else None,
            "kind": kind,
            # "until spring": an end the parser cannot date is still an end.
            "temporary": bool(until)
            or bool(_FOR_NOW.search(folded))
            or bool(re.search(rf"\b{_UNTIL}\b(?!\s*(knie|heup|borst|knee|hip|chest))", folded)),
            "note": None,
        }
    )


def check_reading(reading: Any) -> dict[str, Any]:
    """A reading as stored, checked: from the parser, or from an AI coach that corrects it.
    Raises ValueError with a message written for the one who sent it."""
    if not isinstance(reading, dict):
        raise ValueError("reading must be an object")
    unknown = set(reading) - {
        "sports",
        "exercises",
        "until",
        "review_on",
        "kind",
        "temporary",
        "note",
    }
    if unknown:
        raise ValueError(f"reading: unknown fields {', '.join(sorted(unknown))}")
    sports = reading.get("sports") or []
    if not isinstance(sports, list) or any(s not in SPORTS for s in sports):
        raise ValueError(f"reading.sports: a list of {', '.join(SPORTS)}")
    exercises = []
    for item in reading.get("exercises") or []:
        if not isinstance(item, dict):
            raise ValueError("reading.exercises: a list of objects")
        code = item.get("code")
        words = item.get("label_contains")
        if not code and not words:
            raise ValueError(
                "reading.exercises: each needs code (a Garmin exercise code or category, e.g. "
                "SQUAT or LUNGE/WALKING_LUNGE) or label_contains (words in the exercise's label)"
            )
        if code is not None and (
            not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]+(/[A-Z0-9_]+)?", code)
        ):
            raise ValueError(f"reading.exercises: {code!r} is no Garmin exercise code")
        if words is not None and (not isinstance(words, str) or not 2 <= len(words) <= 60):
            raise ValueError("reading.exercises: label_contains is 2 to 60 characters")
        action = item.get("action") or EXCLUDE
        if action not in (EXCLUDE, ADJUST):
            raise ValueError("reading.exercises: action is exclude or adjust")
        label = str(item.get("label") or words or code)[:80]
        out = {"label": label, "action": action}
        if code:
            out["code"] = code
        if words:
            out["label_contains"] = words
        exercises.append(out)
    if len(exercises) > MAX_EXERCISES:
        raise ValueError(f"reading.exercises: at most {MAX_EXERCISES}")
    dates = {}
    for key in ("until", "review_on"):
        value = reading.get(key)
        if value in (None, ""):
            dates[key] = None
            continue
        try:
            dates[key] = date.fromisoformat(str(value)).isoformat()
        except ValueError as exc:
            raise ValueError(f"reading.{key}: a date (YYYY-MM-DD)") from exc
    kind = reading.get("kind")
    if kind not in (None, *KINDS):
        raise ValueError("reading.kind: advised, preference or null")
    note = reading.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > MAX_NOTE):
        raise ValueError(f"reading.note: a text of at most {MAX_NOTE} characters")
    return {
        "sports": [s for s in SPORTS if s in sports],
        "exercises": exercises,
        "until": dates["until"],
        "review_on": dates["review_on"],
        "kind": kind,
        "temporary": bool(reading.get("temporary")) or dates["until"] is not None,
        "note": (note or "").strip() or None,
    }


def understood(reading: dict[str, Any], tr: Translator = ENGLISH) -> str:
    """The reading in one line for the athlete ("Understood as: …")."""
    from vibesynergy.core.user_datetime import format_user_date

    parts = []
    left_out = [tr(e["label"]) for e in reading.get("exercises") or [] if e["action"] == EXCLUDE]
    care = [tr(e["label"]) for e in reading.get("exercises") or [] if e["action"] == ADJUST]
    if left_out:
        parts.append(tr("leave out {what}", what=", ".join(left_out)))
    if care:
        parts.append(tr("take care with {what}", what=", ".join(care)))
    if reading.get("sports"):
        names = ", ".join(tr(SPORT_LABELS[s]) for s in reading["sports"])
        parts.append(tr("no {what}", what=names))
    if not parts:
        parts.append(tr("nothing the plan leaves out by itself; the AI coach reads your words"))
    if reading.get("until"):
        when = format_user_date(date.fromisoformat(reading["until"]))
        parts.append(tr("until {date}", date=when))
    elif reading.get("temporary"):
        parts.append(tr("for now, no end date"))
    else:
        parts.append(tr("lasting"))
    if reading.get("review_on"):
        when = format_user_date(date.fromisoformat(reading["review_on"]))
        parts.append(tr("review on {date}", date=when))
    if reading.get("kind") == "advised":
        parts.append(tr("advised"))
    elif reading.get("kind") == "preference":
        parts.append(tr("your own preference"))
    if reading.get("note"):
        parts.append(reading["note"])
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]


# --- writing ---------------------------------------------------------------------------------


def _text(text: Any) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("write the limit in your own words (a request or a question)")
    text = " ".join(text.split()) if "\n" not in text else text.strip()
    if len(text) > MAX_TEXT:
        raise ValueError(f"keep a limit within {MAX_TEXT} characters")
    return text


def _author(author: Any) -> str:
    if not isinstance(author, str) or not author.strip():
        raise ValueError("author is required")
    return author.strip()[:100]


def _row(conn: Any, limit_id: str) -> dict[str, Any]:
    found = (
        conn.execute(select(athlete_limit).where(athlete_limit.c.id == limit_id)).mappings().first()
    )
    if found is None:
        raise ValueError(f"no limit {limit_id!r}; see vibesynergy_limits")
    return dict(found)


def _history(conn: Any, limit_id: str, values: dict[str, Any]) -> int:
    return conn.execute(
        athlete_limit_change.insert()
        .values(limit_id=limit_id, **values)
        .returning(athlete_limit_change.c.id)
    ).scalar_one()


def add(
    engine: Engine,
    text: str,
    *,
    author: str,
    today: date,
    injury_id: str | None = None,
    origin: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """A new limit from the athlete's words; the parser reads it. Returns ``{"limit",
    "change_id"}``."""
    from vibesynergy.store.schema import injury

    text = _text(text)
    author = _author(author)
    reading = parse(text, today)
    now = utc_now()
    ident = new_id("lim")
    with engine.begin() as conn:
        if (
            injury_id
            and not conn.execute(select(injury.c.id).where(injury.c.id == injury_id)).first()
        ):
            raise ValueError(f"no complaint {injury_id!r}; see vibesynergy_injuries")
        conn.execute(
            athlete_limit.insert().values(
                id=ident,
                subject_id=SUBJECT,
                text=text,
                reading=reading,
                read_by=PARSER,
                status=ACTIVE,
                started_on=today,
                injury_id=injury_id,
                origin=origin,
                created_at=now,
                updated_at=now,
            )
        )
        change_id = _history(
            conn,
            ident,
            {
                "action": "from_memory" if origin else "add",
                "new_text": text,
                "new_reading": reading,
                "author": author,
                "at": now,
                "reason": (reason or "").strip()[:1000] or None,
            },
        )
    return {
        "limit": get(engine, ident, today),
        "change_id": change_id,
        "how": "added",
        "reshapes": bool(reading["sports"]),
    }


def _reshapes(old: dict[str, Any] | None, new: dict[str, Any] | None) -> bool:
    """Whether a change of reading changes the sports a limit pauses, or their end."""
    old, new = old or {}, new or {}
    if not old.get("sports") and not new.get("sports"):
        return False
    return (old.get("sports"), old.get("until")) != (new.get("sports"), new.get("until"))


def change(
    engine: Engine,
    limit_id: str,
    *,
    author: str,
    today: date,
    text: str | None = None,
    reading: dict[str, Any] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """A new wording (read again by the parser) and/or a corrected reading (the AI coach,
    ``read_by`` ``ai``). Both together: the given reading is kept for the new wording.
    Returns ``{"limit", "change_id"}``; ``change_id`` None when nothing changed."""
    author = _author(author)
    if text is None and reading is None:
        raise ValueError("give the new text, or the corrected reading")
    now = utc_now()
    with engine.begin() as conn:
        row = _row(conn, limit_id)
        if row["status"] != ACTIVE:
            raise ValueError("this limit has ended; add a new one instead")
        new_text = _text(text) if text is not None else row["text"]
        if reading is not None:
            new_reading, read_by = check_reading(reading), AI
        elif new_text != row["text"]:
            new_reading, read_by = parse(new_text, today), PARSER
        else:
            new_reading, read_by = row["reading"], row["read_by"]
        if new_text == row["text"] and new_reading == row["reading"]:
            return {"limit": get(engine, limit_id, today), "change_id": None, "how": None}
        conn.execute(
            update(athlete_limit)
            .where(athlete_limit.c.id == limit_id)
            .values(text=new_text, reading=new_reading, read_by=read_by, updated_at=now)
        )
        change_id = _history(
            conn,
            limit_id,
            {
                "action": "change" if new_text != row["text"] else "reading",
                "old_text": row["text"],
                "new_text": new_text,
                "old_reading": row["reading"],
                "new_reading": new_reading,
                "author": author,
                "at": now,
                "reason": (reason or "").strip()[:1000] or None,
            },
        )
    return {
        "limit": get(engine, limit_id, today),
        "change_id": change_id,
        "how": "changed",
        "reshapes": _reshapes(row["reading"], new_reading),
    }


def end(
    engine: Engine,
    limit_id: str,
    *,
    author: str,
    today: date,
    reason: str | None = None,
) -> dict[str, Any]:
    """End a limit: it stays, as ended, with its history. An advised limit ended before its
    date asks who cleared it, or that it is the athlete's own decision (``reason``)."""
    author = _author(author)
    reason = (reason or "").strip()[:1000] or None
    now = utc_now()
    with engine.begin() as conn:
        row = _row(conn, limit_id)
        if row["status"] != ACTIVE:
            raise ValueError("this limit has already ended")
        reading = row["reading"] or {}
        until = reading.get("until")
        early = until is None or date.fromisoformat(until) > today
        if reading.get("kind") == "advised" and early and not reason:
            raise ValueError(
                "this limit was advised: say who cleared it, or that it is your own decision"
            )
        conn.execute(
            update(athlete_limit)
            .where(athlete_limit.c.id == limit_id)
            .values(status=ENDED, ended_on=today, end_reason=reason, updated_at=now)
        )
        change_id = _history(
            conn,
            limit_id,
            {
                "action": "end",
                "old_text": row["text"],
                "new_text": row["text"],
                "old_reading": row["reading"],
                "new_reading": row["reading"],
                "author": author,
                "at": now,
                "reason": reason,
            },
        )
    return {
        "limit": get(engine, limit_id, today),
        "change_id": change_id,
        "how": "ended",
        "reshapes": bool(reading.get("sports")),
    }


def follow(
    rt: Any, saved: dict[str, Any], *, author: str, today: date, request: str | None = None
) -> dict[str, Any] | None:
    """The plan follows a saved limit change at once, through the normal revision path
    (``plan_changes.follow``: one revision with its cause, notice, undo and comments; the
    replan queued so the AI coach can fine-tune it), and the history row gets the revision.
    Never fails the change itself: a plan that cannot follow says why (``error``)."""
    import logging

    from vibesynergy.query import plan_changes

    if not saved.get("change_id") or not saved.get("how"):
        return None
    ident = saved["limit"]["id"]
    found: dict[str, list[str]] = {saved["how"]: [ident]}
    if saved.get("reshapes"):
        found["sports"] = [ident]
    # The athlete's own change in the portal writes the revision as "athlete": never an
    # agreement a later revision must keep (``plan_builder.AGREED_AUTHORS``), as Doorvoeren.
    plan_author = "athlete" if author == "portal" else author
    try:
        followed = plan_changes.follow(
            rt, limits=found, author=plan_author, today=today, request=request
        )
    except Exception as exc:  # the limit stands; the plan follows on the next revision
        logging.getLogger(__name__).exception("the plan could not follow limit %s", ident)
        return {"revision": None, "error": str(exc)}
    mark_revision(rt.engine, [saved["change_id"]], followed.get("revision"))
    return {k: followed.get(k) for k in ("revision", "queued", "error", "behind", "limits")}


def mark_revision(engine: Engine, change_ids: list[int | None], revision: int | None) -> None:
    """Write the plan revision a change caused next to it in the history."""
    ids = [int(i) for i in change_ids if i]
    if not ids or not revision:
        return
    with engine.begin() as conn:
        conn.execute(
            update(athlete_limit_change)
            .where(athlete_limit_change.c.id.in_(ids))
            .values(revision=int(revision))
        )


# --- reading ---------------------------------------------------------------------------------


def _out(row: dict[str, Any], history: list[dict[str, Any]], today: date, tr: Translator) -> dict:
    reading = row["reading"] or {}
    until = reading.get("until")
    out = {
        "id": row["id"],
        "text": row["text"],
        "reading": reading,
        "read_by": row["read_by"],
        "understood": understood(reading, tr),
        "status": row["status"],
        "started_on": row["started_on"].isoformat(),
        "ended_on": row["ended_on"].isoformat() if row["ended_on"] else None,
        "end_reason": row["end_reason"],
        "injury_id": row["injury_id"],
        "origin": row["origin"],
        # The end date passed: it no longer shapes the plan; end it, extend it or change it.
        "past_until": bool(row["status"] == ACTIVE and until and date.fromisoformat(until) < today),
        "review_due": bool(
            row["status"] == ACTIVE
            and reading.get("review_on")
            and date.fromisoformat(reading["review_on"]) <= today
        ),
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "history": history,
    }
    return out


def _history_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "action": row["action"],
        "old_text": row["old_text"],
        "new_text": row["new_text"],
        "old_reading": row["old_reading"],
        "new_reading": row["new_reading"],
        "author": row["author"],
        "at": row["at"].isoformat(),
        "revision": row["revision"],
        "reason": row["reason"],
    }


def listing(
    engine: Engine,
    today: date,
    *,
    include_ended: bool = True,
    tr: Translator = ENGLISH,
) -> list[dict[str, Any]]:
    """Every limit (active ones first, newest first), each with its reading in words and
    its history (newest first)."""
    query = select(athlete_limit).order_by(athlete_limit.c.created_at.desc())
    if not include_ended:
        query = query.where(athlete_limit.c.status == ACTIVE)
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(query).mappings()]
        changes = [
            dict(r)
            for r in conn.execute(
                select(athlete_limit_change).order_by(
                    athlete_limit_change.c.at.desc(), athlete_limit_change.c.id.desc()
                )
            ).mappings()
        ]
    by_limit: dict[str, list[dict[str, Any]]] = {}
    for c in changes:
        by_limit.setdefault(c["limit_id"], []).append(_history_out(c))
    out = [_out(r, by_limit.get(r["id"], []), today, tr) for r in rows]
    out.sort(key=lambda item: item["status"] != ACTIVE)
    return out


def get(engine: Engine, limit_id: str, today: date, tr: Translator = ENGLISH) -> dict[str, Any]:
    with engine.connect() as conn:
        row = _row(conn, limit_id)
        changes = [
            _history_out(dict(r))
            for r in conn.execute(
                select(athlete_limit_change)
                .where(athlete_limit_change.c.limit_id == limit_id)
                .order_by(athlete_limit_change.c.at.desc(), athlete_limit_change.c.id.desc())
            ).mappings()
        ]
    return _out(row, changes, today, tr)


def active_rows(engine: Engine) -> list[dict[str, Any]]:
    """The active limits (status), as stored; ``on_day`` says which shape a given day."""
    if engine is None:
        return []
    with engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(athlete_limit)
                .where(athlete_limit.c.status == ACTIVE)
                .order_by(athlete_limit.c.created_at)
            ).mappings()
        ]


def on_day(rows: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    """The limits that shape ``day``: active, started, and not past their end date."""
    out = []
    for row in rows:
        reading = row.get("reading") or {}
        until = reading.get("until")
        started = row.get("started_on")
        if isinstance(started, str):
            started = date.fromisoformat(started)
        if started is not None and day < started:
            continue
        if until and day > date.fromisoformat(until):
            continue
        out.append(row)
    return out


def paused_sports(rows: list[dict[str, Any]], day: date) -> dict[str, dict[str, Any]]:
    """Per paused sport the limit that pauses it on ``day``."""
    out: dict[str, dict[str, Any]] = {}
    for row in on_day(rows, day):
        for sport in (row.get("reading") or {}).get("sports") or []:
            out.setdefault(sport, row)
    return out


def exercise_rules(rows: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    """The limits with exercises that shape ``day``, as the workout library reads them."""
    return [
        {"id": r["id"], "text": r["text"], "exercises": r["reading"]["exercises"]}
        for r in on_day(rows, day)
        if (r.get("reading") or {}).get("exercises")
    ]


def _matches(rule: dict[str, Any], exercise: dict[str, Any]) -> int | None:
    """How specifically ``rule`` names ``exercise`` (longer is more specific), or None."""
    code = str(exercise.get("code") or "")
    label = str(exercise.get("label") or "").casefold()
    best = None
    pattern = rule.get("code")
    if pattern and (code == pattern or code.startswith(pattern + "/")):
        best = len(pattern)
    words = rule.get("label_contains")
    if words and words.casefold() in label:
        best = 1000
    return best


def filter_exercises(
    exercises: list[dict[str, Any]], rules: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The method's exercises with the limits applied: an excluded one left out, one to take
    care with kept. Per exercise the most specific rule decides; on a tie, leaving it out.
    Returns the exercises kept and, per limit that changed something, what it changed
    (``{"id", "text", "dropped", "adjusted"}``)."""
    kept: list[dict[str, Any]] = []
    touched: dict[str, dict[str, Any]] = {}
    for exercise in exercises:
        best: tuple[int, int, dict[str, Any]] | None = None
        for limit in rules:
            for rule in limit.get("exercises") or []:
                score = _matches(rule, exercise)
                if score is None:
                    continue
                key = (score, 1 if rule["action"] == EXCLUDE else 0)
                if best is None or key > best[:2]:
                    best = (*key, {"limit": limit, "rule": rule})
        if best is None:
            kept.append(exercise)
            continue
        limit, rule = best[2]["limit"], best[2]["rule"]
        info = touched.setdefault(
            limit["id"], {"id": limit["id"], "text": limit["text"], "dropped": [], "adjusted": []}
        )
        label = str(exercise.get("label") or exercise.get("code") or "")
        if rule["action"] == EXCLUDE:
            info["dropped"].append(label)
        else:
            info["adjusted"].append(label)
            kept.append(exercise)
    return kept, list(touched.values())


def workout_lines(changed: list[dict[str, Any]], lang: str) -> list[str]:
    """The workout's own words about the limits that changed it, in its language."""
    tr = Translator(lang)
    out = []
    for item in changed:
        parts = []
        if item["dropped"]:
            parts.append(tr("without {what}", what=", ".join(item["dropped"])))
        if item["adjusted"]:
            parts.append(tr("take care with {what}", what=", ".join(item["adjusted"])))
        quoted = item["text"] if len(item["text"]) <= 160 else item["text"][:157] + "…"
        out.append(
            tr("Adjusted for your limit “{limit}”: {what}.", limit=quoted, what="; ".join(parts))
        )
    return out


def touched(text: str | None) -> bool:
    """Whether a stored workout text carries a limit's line (it was adjusted for one)."""
    return bool(MARKERS.search(text or ""))


# --- the plan --------------------------------------------------------------------------------


def apply_week(
    sessions: list[dict[str, Any]], rows: list[dict[str, Any]], method: Any
) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]], dict[str, int]]:
    """A week of the season builder with the limits applied: a session of a paused sport
    left out, a strength, mobility or core session built again without the excluded
    exercises (its notes say why). Returns the sessions, per limit how many it left out
    (``dropped``) and changed (``changed``), and per sport the minutes left out. Fixed
    moments stay as they are."""
    from vibesynergy.query import workout_library

    if not rows:
        return sessions, {}, {}
    counts: dict[str, dict[str, int]] = {}
    cut: dict[str, int] = {}
    out = []
    for s in sessions:
        day = date.fromisoformat(s["date"])
        family = "core" if s.get("sport") == "core" else s.get("sport")
        paused = paused_sports(rows, day)
        if not s.get("fixed") and family in paused:
            counts.setdefault(paused[family]["id"], {"dropped": 0, "changed": 0})["dropped"] += 1
            cut[str(family)] = cut.get(str(family), 0) + int(s.get("minutes") or 0)
            continue
        rules = exercise_rules(rows, day)
        template = workout_library.BY_ID.get(str(s.get("template") or ""))
        if s.get("fixed") or not rules or template is None or template.garmin is None:
            out.append(s)
            continue
        try:
            done = workout_library.render(
                template.id, "nl", method, limits=rules, **(s.get("params") or {})
            )
        except (ValueError, KeyError, TypeError):
            out.append(s)
            continue
        if not done.get("limits"):
            out.append(s)
            continue
        for item in done["limits"]:
            counts.setdefault(item["id"], {"dropped": 0, "changed": 0})["changed"] += 1
        out.append({**s, "description": done["text"], "limited": [i["id"] for i in done["limits"]]})
    return out, counts, cut


def season_notes(rows: list[dict[str, Any]], counts: dict[str, dict[str, int]]) -> list[dict]:
    """The revision's lines about what the limits did to the season (the plan's language)."""
    texts = {r["id"]: r["text"] for r in rows}
    out = []
    for ident, n in counts.items():
        parts = []
        if n.get("changed"):
            parts.append(f"{n['changed']} kracht-, mobiliteits- of coretraining(en) aangepast")
        if n.get("dropped"):
            parts.append(f"{n['dropped']} sessie(s) weggelaten")
        quoted = texts.get(ident, "")
        out.append(
            {
                "kind": "limit",
                "limit": ident,
                "text": f"Beperking “{quoted[:160]}”: {', '.join(parts)}.",
            }
        )
    return out


def plan_sessions(
    engine: Engine, today: date, *, rebuilt_from: date | None = None
) -> dict[str, Any]:
    """The session changes the limits ask for now, from tomorrow (a revision never changes
    today or the past): the strength, mobility and core sessions a template built whose
    exercises a limit changes now, or changed before, built again; and the planned sessions
    of a paused sport taken out (before ``rebuilt_from`` when the season builder rebuilt
    from there, which leaves those out itself). Agreements (the athlete's yes) stay.
    Returns ``{"sessions", "rebuilt", "taken_out"}``."""
    from vibesynergy.query import plan_builder, plan_model, workout_rerender
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return {"sessions": [], "rebuilt": 0, "taken_out": 0}
    tomorrow = today + timedelta(days=1)
    agreed = plan_builder.agreements(engine, plan_id)
    found = workout_rerender.changes(engine, tomorrow, today, only_limits=True)
    with engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date >= tomorrow,
                )
            ).mappings()
        ]
    by_id = {r["id"]: r for r in rows}
    limits_now = active_rows(engine)
    items: list[dict[str, Any]] = []
    out_ids: set[str] = set()
    for r in rows:
        if rebuilt_from is not None and r["date"] >= rebuilt_from:
            continue
        family = plan_builder._row_family(r["sport"], r.get("slot"))  # pyright: ignore[reportPrivateUsage]
        if family in paused_sports(limits_now, r["date"]) and r["version"] not in agreed:
            items.append({"id": r["id"], "remove": True})
            out_ids.add(r["id"])
    rebuilt = 0
    for c in found["changes"]:
        row = by_id.get(c["session_id"])
        if row is None or c["session_id"] in out_ids or row["version"] in agreed:
            continue
        rebuilt += 1
        items.append(
            {
                "id": c["session_id"],
                "date": date.fromisoformat(c["date"]),
                "name": c["name"],
                "sport": c["sport"],
                "description": c["description"],
                "template": c["template"],
                "slot": row.get("slot"),
                "layer": row.get("layer") or "season",
            }
        )
    return {"sessions": items, "rebuilt": rebuilt, "taken_out": len(out_ids)}


# --- the AI coach and the replan trigger -----------------------------------------------------


def for_coach(engine: Engine, day: date) -> list[dict[str, Any]]:
    """The active limits for an AI coach: the athlete's words, the reading and whether it
    shapes ``day``. A limit narrows what a method offers; it never loosens a safety rule."""
    rows = active_rows(engine)
    shaping = {r["id"] for r in on_day(rows, day)}
    return [
        {
            "id": r["id"],
            "text": r["text"],
            "reading": r["reading"],
            "read_by": r["read_by"],
            "understood": understood(r["reading"] or {}),
            "since": r["started_on"].isoformat(),
            "in_force": r["id"] in shaping,
            "injury_id": r["injury_id"],
        }
        for r in rows
    ]


def _digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()[:16]


def fingerprint(engine: Engine, day: date) -> dict[str, dict[str, str]]:
    """The replan trigger's inputs (``coach_runner.replan``): per limit in force on ``day``
    a hash of its text and reading (``all``), and of its sports and end (``sports``: a
    change there reshapes the season, the rest only the exercises)."""
    rows = on_day(active_rows(engine), day)
    return {
        "all": {r["id"]: _digest([r["text"], r["reading"]]) for r in rows},
        "sports": {
            r["id"]: _digest([r["reading"].get("sports"), r["reading"].get("until")])
            for r in rows
            if (r.get("reading") or {}).get("sports")
        },
    }


def cause_items(engine: Engine, found: dict[str, Any], tr: Translator) -> list[dict[str, Any]]:
    """The revision's cause per changed limit ("Limit added: …"), in the athlete's language."""
    texts = {
        "added": "Limit added: {limit}",
        "changed": "Limit changed: {limit}",
        "ended": "Limit ended: {limit}",
    }
    out = []
    with engine.connect() as conn:
        for how in ("added", "changed", "ended"):
            for ident in found.get(how) or []:
                row = conn.execute(
                    select(athlete_limit.c.text).where(athlete_limit.c.id == ident)
                ).first()
                if row is None:
                    continue
                quoted = row.text if len(row.text) <= 120 else row.text[:117] + "…"
                out.append(
                    {
                        "kind": "limit",
                        "id": ident,
                        "what": how,
                        "text": tr(texts[how], limit=f"“{quoted}”"),
                    }
                )
    return out


# --- moving a coach-memory item into a limit -------------------------------------------------


def from_memory(
    engine: Engine,
    item_id: str,
    *,
    author: str,
    today: date,
    apply: bool = True,
) -> dict[str, Any]:
    """Turn one item of the AI coach's memory (Coach → Memory, ``coach.memory_write``) into
    a limit, keeping its text word for word, and retire the item there (it stays in the
    memory's history, inactive, so its own undo still works). One source for the
    restriction from then on. ``apply`` False: only say what it would do.

    The item may be the athlete's own or the coach's. Refused when it is not in memory, is
    already retired, or was moved before."""
    from vibesynergy.query import coach

    current = coach.state(engine, "context")
    active = current.get("active") or {}
    items = [dict(r) for r in (active.get("payload") or {}).get("constraints") or []]
    found = next((r for r in items if r.get("id") == item_id), None)
    if found is None:
        raise ValueError(f"no coach-memory item {item_id!r}; see vibesynergy_coach_state")
    if not found.get("active", True):
        raise ValueError(f"coach-memory item {item_id!r} is retired already")
    origin = f"memory:{item_id}"
    with engine.connect() as conn:
        moved = conn.execute(
            select(athlete_limit.c.id).where(athlete_limit.c.origin == origin)
        ).first()
    if moved is not None:
        raise ValueError(f"coach-memory item {item_id!r} is limit {moved.id} already")
    plan = {
        "item": {k: found.get(k) for k in ("id", "kind", "text", "source")},
        "reading": parse(_text(found["text"]), today),
        "applied": False,
    }
    if not apply:
        return plan
    saved = add(
        engine,
        found["text"],
        author=author,
        today=today,
        origin=origin,
        reason=f"moved from coach memory item {item_id}",
    )
    found["active"] = False
    for row in items:
        if row.get("id") == item_id:
            row["active"] = False
    coach.apply_active(
        engine,
        "context",
        {"constraints": items},
        expected_version=current["version"],
        reason=f"moved to Limits as {saved['limit']['id']}",
        actor=author,
    )
    return {**plan, **saved, "applied": True}
