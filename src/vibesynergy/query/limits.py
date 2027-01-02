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
from vibesynergy.i18n import ENGLISH, Refusal, Translator
from vibesynergy.store.schema import athlete_limit, athlete_limit_change

SUBJECT = 1
ACTIVE, ENDED = "active", "ended"
PARSER, AI = "parser", "ai"
# The plan's sport families a limit can pause (``plan.family`` and the builder's sports).
SPORTS = ("run", "ride", "swim", "strength", "mobility", "core")
EXCLUDE, ADJUST, ALLOW = "exclude", "adjust", "allow"
KINDS = ("advised", "preference")
MAX_TEXT = 1000
MAX_EXERCISES = 24
MAX_NOTE = 500
# The line a workout gets when a limit changed it ("Adjusted for your limit …"); ``MARKERS``
# finds it again in a stored workout (both languages), so a later change of the limit
# rebuilds that workout too.
MARKERS = re.compile(r"^(Adjusted for your limit|Aangepast voor je beperking)\b", re.MULTILINE)

# The sports whose sessions carry the text of a limit that has no reading (#736).
CUE_SPORTS = ("strength", "core", "swim")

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
    (r"goblet(?: squats?)?", "SQUAT/GOBLET_SQUAT", "goblet squat"),
    (r"squat\w*|\bhurk\w*|kniebuig\w*", "SQUAT", "squats"),
    (r"hip thrusts?|heupbrug\w*|glute bridges?|\bbridges?\b", "HIP_RAISE", "hip raises"),
    (r"calf raises?|kuitheff\w*", "CALF_RAISE", "calf raises"),
    (r"\bplanks?\b|\bplanken\b", "PLANK", "planks"),
    (r"crunch\w*|buikspier\w*", "CRUNCH", "crunches"),
    (r"sit[- ]?ups?", "SIT_UP", "sit-ups"),
    (r"leg raises?|knee raises?|beenheff\w*|knieheff\w*", "LEG_RAISE", "leg raises"),
    # Not "two days in a row".
    (r"(?<!in a )(?<!in an )\brows?\b|\broeitrek\w*", "ROW", "rows"),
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
# A "no" that is not about an activity: "no problem with running", "geen pijn bij
# hardlopen", "I don't want to stop running", "not more than 3 runs". Taken out first.
_BENIGN = re.compile(
    r"\b(?:no|geen)\s+(?:problem\w*|probleem\w*|pain|pijn|issues?|last|klachten)\b|"
    r"\b(?:don'?t|do not|not|niet|nooit|never)\s+(?:want to\s+|willen\s+)?"
    r"(?:stop\w*|quit\w*|ophouden)\b|"
    r"\b(?:not|no|niet|geen)\s+(?:more|meer)\s+(?:than|dan)\b"
)
_CARE = re.compile(
    r"\b(only|max\w*|at most|up to|light\w*|less|careful\w*|alleen|hooguit|slechts|"
    r"licht\w*|minder|voorzichtig\w*|half|halve)\b"
)
# What narrows an exercise to one way of doing it ("no deadlift from the floor", "no squats
# with a barbell"): the exercise is then taken care with, never left out as a whole.
_QUALIFIER = re.compile(
    r"\b(?:from the (?:floor|ground)|off the floor|vanaf de (?:grond|vloer)|van de grond|"
    r"with (?:a |the )?(?:barbell|bar|weights?|dumbbells?|kettlebells?)|"
    r"met (?:een |de )?(?:barbell|stang|halters?|gewicht\w*|dumbbells?|kettlebells?)|"
    r"heavy|zwa(?:ar|re)|deep|diep\w*|below parallel|weighted|explosive\w*|explosie\w*|"
    r"(?:to|tot) (?:knee|hip|chest|knie|heup|borst)\w*(?: height| hoogte)?|"
    r"single[- ]leg|op één been|full range)\b"
)
# A condition after the exercise ("on weekdays", "after a run", "bij pijn", "in a row"): the
# parser cannot read it, so it takes care rather than leaving out.
_CONDITION = re.compile(
    r"\b(on|op|in|at|after|na|before|when|als|wanneer|if|bij|during|tijdens|outside|buiten|"
    r"days?|dagen|achter elkaar)\b"
)
# "goblet is fine", "lunges mogen wel": that exercise stays as it is for this limit.
_ALLOW = re.compile(
    r"\b(?:is|are|zijn)\s+(?:fine|ok|okay|allowed|prima|goed|toegestaan)\b|"
    r"\b(?:mag|mogen|kan|kunnen)\s+wel\b|\bwel toegestaan\b"
)
# The words right before a sport that pause it ("no running", "stop met zwemmen").
_SPORT_NO = (
    r"(?:no|not|never|geen|niet|nooit|skip|avoid|vermijd|pause|pauzeer|don'?t|do not|"
    r"stop(?:pen)?(?:\s+(?:met|with))?)\s+(?:more\s+|any\s+|meer\s+)?"
)
# A sport named with one of these is about a kind of training (trail, intervals), not the
# sport as a whole: the AI coach reads it, nothing is suggested.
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
_BEFORE = r"(?:before|vóór|voor)"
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


def _names_exercise(clause: str) -> bool:
    low = clause.casefold()
    return any(re.search(words, low) for words, _code, _label in _EXERCISES)


def _clauses(text: str) -> list[tuple[str, str]]:
    """The text cut where a new thought starts: a full stop, comma, semicolon or line, and
    "but" or "maar" ("and" joins: "no squats and lunges" is one thought). As written.

    Per clause also its **instruction**: the clause with what follows it in the same
    sentence up to the next clause that names an exercise ("RDL only to knee height, back
    neutral"). That is what a workout quotes for the exercise; a sentence that names no
    exercise (the complaint itself) is never quoted."""
    out: list[tuple[str, str]] = []
    for sentence in re.split(r"[;\n]|\.(?:\s|$)", text):
        parts = [
            " ".join(p.split())
            for p in re.split(r",|\b(?:but|maar)\b", sentence, flags=re.IGNORECASE)
            if p and p.strip()
        ]
        for i, clause in enumerate(parts):
            words = [clause]
            for after in parts[i + 1 :]:
                if _names_exercise(after):
                    break
                words.append(after)
            out.append((clause, ", ".join(words)))
    return out


# What may follow a paused sport and still leave the whole sport paused: a period, nothing
# else ("no running in the dark" or "no running after strength" is a condition).
_PERIOD_TAIL = re.compile(
    rf"\b{_UNTIL}\b.*$|\b(?:while|zolang|as long as)\b.*$|"
    r"\b(?:any ?more|meer|please|graag|for a while|voorlopig|even|right now|nu|"
    r"at the moment|op dit moment|for now|for the time being|tijdelijk|"
    r"this (?:week|month)|deze (?:week|maand))\b"
)


SAID_MAX = 140


def short(text: str, limit: int = SAID_MAX) -> str:
    """At most ``limit`` characters, cut at a word, never in one."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:")
    return cut + "…"


def _said(clause: str) -> str:
    """The athlete's instruction as a workout can quote it: no quote marks, whole (a
    clause is never cut; only an absurdly long one is, at a word)."""
    return short(re.sub(r"[\"“”\\]", "", clause).strip(" ."), 2 * SAID_MAX)


def _asks(part: str) -> bool:
    """Whether words ask something (a "no", "only", "light", "X is fine"), unlike a
    sentence that describes the complaint ("my back gets stiff after heavy deadlifts")."""
    low = _BENIGN.sub(" ", part.casefold())
    return bool(_NO.search(low) or _CARE.search(low) or _ALLOW.search(low))


def instructions(said: str) -> list[str]:
    """The instructions in a stored ``said``, whole: per clause that names an exercise and
    asks something, that clause with the rest of its sentence up to the next exercise
    ("RDL only to knee height, back neutral"). A descriptive sentence (the complaint) is
    left out, also when it names an exercise. Words that name no exercise at all (an AI
    coach's own short reading, "keep the back neutral") are its instruction as written."""
    out: list[str] = []
    named = False
    for clause, instruction in _clauses(said):
        if not _names_exercise(clause):
            continue
        named = True
        if _asks(instruction) and instruction not in out:
            out.append(instruction)
    if not named:
        out = [p.strip() for p in said.split(";") if p.strip()]
    return out


def fit(parts: list[str], limit: int = SAID_MAX, first: list[str] | None = None) -> str:
    """Whole instructions joined with "; " within ``limit`` characters: those in ``first``
    (the ones naming this exercise) go first, a later one that does not fit is left out
    whole. Never cut in a clause: the first one always stays, also when it is long."""
    first = first or []
    ordered = [p for p in parts if p in first] + [p for p in parts if p not in first]
    out: list[str] = []
    for part in ordered:
        if part in out:
            continue
        if out and len("; ".join([*out, part])) > limit:
            continue
        out.append(part)
    return "; ".join(out)


def _naming(parts: list[str], code: str) -> list[str]:
    """The instructions that name the exercise with this Garmin code (or its category)."""
    words = [w for w, c, _label in _EXERCISES if c == code or code.startswith(c + "/")]
    exact = [w for w, c, _label in _EXERCISES if c == code]
    for pattern in (exact, words):
        found = [p for p in parts if any(re.search(w, p.casefold()) for w in pattern)]
        if found:
            return found
    return []


def _sport_pause(folded: str, today: date) -> tuple[list[str], date | None]:
    """The sports a clause asks to pause as a whole ("no running for two weeks"), with an
    end read from "before <date>"; a condition, a kind of training or a "no" that is not
    about the sport pauses nothing."""
    if _KIND_OF.search(folded):
        return [], None
    found: list[str] = []
    before = None
    for words, sport in _SPORTS:
        hit = re.search(_SPORT_NO + words, folded)
        if hit is None:
            continue
        tail = folded[hit.end() :]
        date_before = _date_after(_BEFORE, tail, today)
        if date_before is not None:
            before = date_before - timedelta(days=1)
            tail = re.sub(rf"\b{_BEFORE}\b.*$", "", tail)
        tail = _DURATION.sub(" ", tail)
        tail = _PERIOD_TAIL.sub(" ", tail)
        if re.sub(r"[\s!?.:'-]+", "", tail):
            continue  # a condition: "in the dark", "after strength training", "on asphalt"
        found.append(sport)
    return found, before


def parse(text: str, today: date) -> dict[str, Any]:
    """What the plan can act on in the athlete's words: the obvious cases only, and when
    unsure the milder reading. Anything it does not recognise is left for the AI coach (and
    shown as the athlete wrote it).

    - An exercise after a "no" is left out (``exclude``), unless something narrows it ("from
      the floor", "with a barbell", "heavy", "to knee height") or a condition follows it ("on
      weekdays", "bij pijn"): then it is taken care with (``adjust``), with the athlete's
      words on that exercise's step. "Only", "light", "half" also take care. "X is fine"
      keeps X as it is. An exercise named without any of these does nothing.
    - A sport is never paused by the parser: "no running for two weeks" is a **suggestion**
      (``suggested_sports``) the athlete confirms with one tap, and only then the plan
      leaves those sessions out. A condition ("in the dark", "op asfalt", "after strength
      training"), a kind of training (trail, intervals) or a "no" that is not about the
      sport ("no problem with running", "not more than 3 runs") suggests nothing."""
    folded = " ".join(text.casefold().split())
    exercises: dict[str, dict[str, Any]] = {}
    suggested: list[str] = []
    before: date | None = None
    strength = {EXCLUDE: 2, ADJUST: 1, ALLOW: 0}
    for clause, instruction in _clauses(text):
        low = _BENIGN.sub(" ", clause.casefold())
        care = bool(_CARE.search(low))
        allow = bool(_ALLOW.search(low))
        named = False
        taken: list[tuple[int, int]] = []
        for words, code, label in _EXERCISES:
            for found in re.finditer(words, low):
                if any(s <= found.start() < e for s, e in taken):
                    continue  # "split squat" already took this "squat"
                taken.append(found.span())
                named = True
                no = bool(_NO.search(low[: found.start()]))
                tail = low[found.end() :]
                if allow and not no:
                    action = ALLOW
                elif no and not care and not _QUALIFIER.search(low) and not _CONDITION.search(tail):
                    action = EXCLUDE
                elif no or care:
                    action = ADJUST
                else:
                    # Named without a request: nothing to do. A qualifier alone ("stiff
                    # after heavy deadlifts") describes the complaint; it asks nothing.
                    continue
                known = exercises.get(code)
                said = _said(instruction)
                # The stricter reading wins when an exercise is named twice; with the same
                # action both instructions are kept.
                if known is None or strength[action] > strength[known["action"]]:
                    exercises[code] = {"code": code, "label": label, "action": action, "said": said}
                elif strength[action] == strength[known["action"]] and said not in known["said"]:
                    known["said"] = fit([*instructions(known["said"]), said], 2 * SAID_MAX)
                break
        if named:
            continue
        sports, until_before = _sport_pause(low, today)
        for sport in sports:
            if sport not in suggested:
                suggested.append(sport)
        before = before or until_before
    until = _date_after(_UNTIL, folded, today) or before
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
            "sports": [],
            "suggested_sports": suggested,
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


def _instead(value: Any) -> dict[str, str] | None:
    """The exercise the athlete does instead of an excluded one (#787): ``{"code", "label"}``,
    the code a Garmin exercise code (``BENCH_PRESS/KETTLEBELL_CHEST_PRESS``). None: no
    substitute."""
    if value in (None, ""):
        return None
    if not isinstance(value, dict):
        raise ValueError("reading.exercises: instead is an object with code and label")
    code, label = value.get("code"), value.get("label")
    if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]+/[A-Z0-9_]+", code):
        raise ValueError(
            "reading.exercises: instead.code is a Garmin exercise code (CATEGORY/NAME)"
        )
    if label is not None and not isinstance(label, str):
        raise ValueError("reading.exercises: instead.label is a text")
    from vibesynergy.query.workouts import _load_catalog  # pyright: ignore[reportPrivateUsage]

    category, _, name = code.partition("/")
    if (category, name) not in _load_catalog()[0]:
        raise ValueError(f"reading.exercises: instead.code {code} is not in Garmin's library")
    return {"code": code, "label": (label or "").strip()[:80] or code}


def check_reading(reading: Any) -> dict[str, Any]:
    """A reading as stored, checked: from the parser, or from an AI coach that corrects it.
    Raises ValueError with a message written for the one who sent it."""
    if not isinstance(reading, dict):
        raise ValueError("reading must be an object")
    unknown = set(reading) - {
        "sports",
        "suggested_sports",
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
    suggested = reading.get("suggested_sports") or []
    if not isinstance(suggested, list) or any(s not in SPORTS for s in suggested):
        raise ValueError(f"reading.suggested_sports: a list of {', '.join(SPORTS)}")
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
        if action not in (EXCLUDE, ADJUST, ALLOW):
            raise ValueError("reading.exercises: action is exclude, adjust or allow")
        said = item.get("said")
        if said is not None and (not isinstance(said, str) or len(said) > 2 * SAID_MAX):
            raise ValueError(
                f"reading.exercises: said is the athlete's words, at most {2 * SAID_MAX}"
            )
        label = str(item.get("label") or words or code)[:80]
        out: dict[str, Any] = {"label": label, "action": action}
        instead = _instead(item.get("instead"))
        if instead:
            if action != EXCLUDE:
                raise ValueError("reading.exercises: instead goes with action exclude")
            out["instead"] = instead
        if code:
            out["code"] = code
        if words:
            out["label_contains"] = words
        if said and said.strip():
            out["said"] = _said(said)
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
        # A sport pause read from the words waits for the athlete's yes (``confirm``).
        "suggested_sports": [s for s in SPORTS if s in suggested and s not in sports],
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
    left_out = [
        tr(e["label"])
        for e in reading.get("exercises") or []
        if e["action"] == EXCLUDE and not e.get("instead")
    ]
    swapped = [
        tr("{what} instead of {other}", what=e["instead"]["label"], other=e["label"])
        for e in reading.get("exercises") or []
        if e["action"] == EXCLUDE and e.get("instead")
    ]
    care = [tr(e["label"]) for e in reading.get("exercises") or [] if e["action"] == ADJUST]
    kept = [tr(e["label"]) for e in reading.get("exercises") or [] if e["action"] == ALLOW]
    if left_out:
        parts.append(tr("leave out {what}", what=", ".join(left_out)))
    if swapped:
        parts.append(", ".join(swapped))
    if care:
        parts.append(tr("take care with {what}", what=", ".join(care)))
    if kept and (left_out or care or swapped):
        parts.append(tr("{what} stays", what=", ".join(kept)))
    if reading.get("sports"):
        names = ", ".join(tr(SPORT_LABELS[s]) for s in reading["sports"])
        parts.append(tr("no {what}", what=names))
    if reading.get("suggested_sports"):
        names = ", ".join(tr(SPORT_LABELS[s]) for s in reading["suggested_sports"])
        parts.append(tr("pause {what}? (waits for your confirmation)", what=names))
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
        raise Refusal("keep a limit within {n} characters", n=MAX_TEXT)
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


def confirmed(reading: dict[str, Any], keep: list[str] | None = None) -> dict[str, Any]:
    """The reading with its suggested sport pauses confirmed (all of them, or only those in
    ``keep``): from then on the plan leaves those sessions out."""
    suggested = list(reading.get("suggested_sports") or [])
    take = suggested if keep is None else [s for s in suggested if s in keep]
    return check_reading(
        {
            **reading,
            "sports": [*(reading.get("sports") or []), *take],
            "suggested_sports": [s for s in suggested if s not in take],
        }
    )


_STRICT = {EXCLUDE: 2, ADJUST: 1, ALLOW: 0}


def add(
    engine: Engine,
    text: str,
    *,
    author: str,
    today: date,
    injury_id: str | None = None,
    origin: str | None = None,
    reason: str | None = None,
    confirm_sports: bool = False,
) -> dict[str, Any]:
    """A new limit from the athlete's words; the parser reads it. A sport pause it reads
    is a suggestion until confirmed (``confirm_sports``: the athlete said so himself).
    Returns ``{"limit", "change_id"}``."""
    from vibesynergy.store.schema import injury

    text = _text(text)
    author = _author(author)
    reading = parse(text, today)
    if confirm_sports:
        reading = confirmed(reading)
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
        "warnings": conflicts(engine, reading),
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
    confirm_sports: bool = False,
) -> dict[str, Any]:
    """A new wording (read again by the parser) and/or a corrected reading (the AI coach,
    ``read_by`` ``ai``). Both together: the given reading is kept for the new wording.
    ``confirm_sports``: the athlete confirms the sport pauses suggested from his words (also
    on its own, without text or reading). A new wording keeps a pause he confirmed while
    the words still ask for it. Who may make which change is the caller's business
    (``narrows``, the plan's proposals). Returns ``{"limit", "change_id"}``; ``change_id``
    None when nothing changed."""
    author = _author(author)
    if text is None and reading is None and not confirm_sports:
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
            # A pause he confirmed stays confirmed while the new words still ask for it.
            new_reading = confirmed(new_reading, (row["reading"] or {}).get("sports") or [])
        else:
            new_reading, read_by = row["reading"], row["read_by"]
        if confirm_sports:
            new_reading = confirmed(new_reading)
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
                "action": "change"
                if new_text != row["text"]
                else "reading"
                if reading is not None
                else "confirm",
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
        "warnings": conflicts(engine, new_reading),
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
    date asks who cleared it, or that it is the athlete's own decision (``reason``). The
    plan follows as for any change: the season is built again as the method has it. There
    is no return ramp of its own here; the revision's cause ("Limit ended") reaches the AI
    coach's replan run, which eases a sport back in after a pause."""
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
        "author_name": None,
        "at": row["at"].isoformat(),
        "revision": row["revision"],
        "reason": row["reason"],
    }


def author_names(engine: Engine, authors: set[str]) -> dict[str, str]:
    """Who wrote a history row, by name: an AI app (``client:<id>``, ``pat:<id>``) by the
    name the athlete gave it, a share link (``share:<id>``) by its title."""
    from vibesynergy.query import chat_approval
    from vibesynergy.store.schema import share_link

    out: dict[str, str] = {}
    links = sorted(a.removeprefix("share:") for a in authors if a.startswith("share:"))
    if links:
        with engine.connect() as conn:
            for row in conn.execute(
                select(share_link.c.id, share_link.c.title).where(share_link.c.id.in_(links))
            ):
                out[f"share:{row.id}"] = row.title
    for author in authors:
        if author == "client:coach-runner" or not author.startswith(("client:", "pat:")):
            continue
        client = author.removeprefix("client:")
        name = chat_approval.app_name(engine, client)
        if name and name != client:
            out[author] = name
    return out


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
    names = author_names(engine, {c["author"] for c in changes})
    by_limit: dict[str, list[dict[str, Any]]] = {}
    for c in changes:
        item = _history_out(c)
        item["author_name"] = names.get(c["author"])
        by_limit.setdefault(c["limit_id"], []).append(item)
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


def unread(row: dict[str, Any]) -> bool:
    """A limit whose reading has nothing the plan builder acts on (no paused sport, no
    exercise): its words are all there is (#736)."""
    reading = row.get("reading") or {}
    return not reading.get("sports") and not reading.get("exercises")


def exercise_rules(rows: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    """The limits that shape ``day``, as the workout library reads them: those with
    exercises, and those with an empty reading (``cue``: their text goes on the sessions of
    ``CUE_SPORTS`` as a reminder, #736)."""
    out = []
    for r in on_day(rows, day):
        if (r.get("reading") or {}).get("exercises"):
            out.append({"id": r["id"], "text": r["text"], "exercises": r["reading"]["exercises"]})
        elif unread(r):
            out.append({"id": r["id"], "text": r["text"], "exercises": [], "cue": True})
    return out


def cue_items(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the limits with an empty reading change in a workout: their text, as a reminder
    (shaped like ``filter_exercises``'s items, with ``cue``)."""
    return [
        {
            "id": r["id"],
            "text": r["text"],
            "dropped": [],
            "adjusted": [],
            "swapped": [],
            "said": [],
            "cue": short(re.sub(r"\s+", " ", str(r["text"])).strip()),
        }
        for r in rules
        if r.get("cue")
    ]


def _matches(rule: dict[str, Any], exercise: dict[str, Any]) -> int | None:
    """How specifically ``rule`` names ``exercise`` (longer is more specific), or None."""
    code = str(exercise.get("code") or "")
    named = exercise.get("label_all") or exercise.get("label") or ""
    if isinstance(named, dict):
        named = " ".join(str(v) for v in named.values())
    label = str(named).casefold()
    best = None
    pattern = rule.get("code")
    if pattern and (code == pattern or code.startswith(pattern + "/")):
        best = len(pattern)
    words = rule.get("label_contains")
    if words and words.casefold() in label:
        best = 1000
    return best


def _winner(limit: dict[str, Any], exercise: dict[str, Any]) -> dict[str, Any] | None:
    """The rule of ``limit`` that decides about ``exercise``: the most specific one, on a tie
    the stricter one. None when no rule names it."""
    best: tuple[int, int, dict[str, Any]] | None = None
    for rule in limit.get("exercises") or []:
        score = _matches(rule, exercise)
        if score is None:
            continue
        key = (score, _STRICT[rule["action"]])
        if best is None or key > best[:2]:
            best = (*key, rule)
    return best[2] if best is not None else None


def _decisions(
    exercise: dict[str, Any], rules: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Per limit that excludes or adjusts ``exercise``, the limit and its rule, the strictest
    first."""
    found = [(limit, rule) for limit in rules if (rule := _winner(limit, exercise)) is not None]
    out = [(limit, rule) for limit, rule in found if rule["action"] != ALLOW]
    return sorted(out, key=lambda d: _STRICT[d[1]["action"]], reverse=True)


def _excluded(decisions: list[tuple[dict[str, Any], dict[str, Any]]]) -> bool:
    return bool(decisions) and decisions[0][1]["action"] == EXCLUDE


def _substitute(
    decisions: list[tuple[dict[str, Any], dict[str, Any]]], rules: list[dict[str, Any]]
) -> dict[str, str] | None:
    """The exercise that takes the place of an excluded one (#787): every limit that
    excludes it names one (the first named wins), and no limit excludes that one in turn.
    Otherwise None: the exercise is left out."""
    excluding = [rule for _, rule in decisions if rule["action"] == EXCLUDE]
    if not excluding or any(not r.get("instead") for r in excluding):
        return None
    swap = excluding[0]["instead"]
    return None if _excluded(_decisions(swap, rules)) else swap


def _with_cue(label: str, code: str, cues: list[str]) -> str:
    """An exercise's step with the athlete's own instruction, so the watch shows it: whole
    clauses, the one naming this exercise first, never the complaint."""
    cue = fit(cues, SAID_MAX, first=_naming(cues, code))
    return f"{label}: {cue}" if cue else f"{label} (!)"


def filter_exercises(
    exercises: list[dict[str, Any]], rules: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The method's exercises with the limits applied. Per limit the most specific rule for
    an exercise decides (on a tie the stricter one): ``allow`` keeps it as it is for that
    limit ("goblet is fine"), ``adjust`` keeps it with the athlete's words on its step,
    ``exclude`` leaves it out. Across limits the strictest wins. Returns the exercises kept
    and, per limit that changed something, what it changed (``{"id", "text", "dropped",
    "adjusted", "said"}``: ``said`` the athlete's instructions that named them)."""
    kept: list[dict[str, Any]] = []
    touched: dict[str, dict[str, Any]] = {}
    # What stays in the workout by itself, before or after a swap: no substitute repeats it.
    own = {e.get("code") for e in exercises if not _excluded(_decisions(e, rules))}
    for exercise in exercises:
        decisions = _decisions(exercise, rules)
        if not decisions:
            kept.append(exercise)
            continue
        label = str(exercise.get("label") or exercise.get("code") or "")
        excluded = _excluded(decisions)
        swap = _substitute(decisions, rules) if excluded else None
        if swap is not None and (
            swap["code"] in own or swap["code"] in {k.get("code") for k in kept}
        ):
            swap = None  # the substitute is in the workout already: this one is left out
        # The limits on the substitute itself: their instruction goes on its step too.
        care = _decisions(swap, rules) if swap is not None else []
        cues: list[str] = []
        said_by = [(d, False) for d in decisions] + [(d, True) for d in care]
        for (limit, rule), on_swap in said_by:
            if excluded and rule["action"] != EXCLUDE and not on_swap:
                continue
            info = touched.setdefault(
                limit["id"],
                {
                    "id": limit["id"],
                    "text": limit["text"],
                    "dropped": [],
                    "adjusted": [],
                    "swapped": [],
                    "said": [],
                },
            )
            if on_swap and swap is not None:
                info["adjusted"].append(swap["label"])
            elif excluded and swap is not None:
                info["swapped"].append(f"{swap['label']} ({label})")
            else:
                info["dropped" if excluded else "adjusted"].append(label)
            for said in instructions(str(rule.get("said") or "")):
                if said not in info["said"]:
                    info["said"].append(said)
                if said not in cues and (on_swap or not excluded):
                    cues.append(said)
        if swap is not None:
            step = _with_cue(swap["label"], swap["code"], cues) if care else swap["label"]
            kept.append({**exercise, "code": swap["code"], "label": step})
        elif not excluded:
            step = _with_cue(label, str(exercise.get("code") or ""), cues)
            kept.append({**exercise, "label": step})
    return kept, list(touched.values())


def workout_lines(changed: list[dict[str, Any]], lang: str) -> list[str]:
    """The workout's own words about the limits that changed it, in its language: what was
    left out or taken care with, and the athlete's instruction that named it (not the start
    of a long text)."""
    tr = Translator(lang)
    out = []
    for item in changed:
        if item.get("cue"):
            what = tr("keep this in mind: “{what}”", what=item["cue"])
            out.append(tr("Adjusted for your limit: {what}.", what=what))
            continue
        parts = []
        if item["dropped"]:
            parts.append(tr("without {what}", what=", ".join(item["dropped"])))
        if item.get("swapped"):
            parts.append(tr("swapped {what}", what=", ".join(item["swapped"])))
        if item["adjusted"]:
            parts.append(tr("take care with {what}", what=", ".join(item["adjusted"])))
        said = fit(list(item.get("said") or []), 2 * SAID_MAX)
        what = "; ".join(parts) + (f" (“{said}”)" if said else "")
        out.append(tr("Adjusted for your limit: {what}.", what=what))
    return out


def touched(text: str | None) -> bool:
    """Whether a stored workout text carries a limit's line (it was adjusted for one)."""
    return bool(MARKERS.search(text or ""))


# --- the plan --------------------------------------------------------------------------------


def apply_week(
    sessions: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    method: Any,
    by_stamp: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]], dict[str, int]]:
    """A week of the season builder with the limits applied: a session of a paused sport
    left out, a strength, mobility or core session built again without the excluded
    exercises (its notes say why). Returns the sessions, per limit how many it left out
    (``dropped``) and changed (``changed``), and per sport the minutes left out. Fixed
    moments stay as they are. A plan template's workout is built with the method it was made
    with (``template_season.method_for``)."""
    from vibesynergy.query import template_season, workout_library

    if not rows:
        return sessions, {}, {}
    base, by_stamp = method, by_stamp or template_season.Methods()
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
        method = by_stamp(s, base)
        template = workout_library.template(str(s.get("template") or ""), method)
        if (
            s.get("fixed")
            or not rules
            or template is None
            or (template.garmin is None and template.sport not in CUE_SPORTS)
        ):
            out.append(s)
            continue
        try:
            done = workout_library.render(
                template.id,
                method.lang if method else "nl",
                method,
                limits=rules,
                on=day,  # equipment that is away then stays away (#256)
                **(s.get("params") or {}),
            )
        except workout_library.EmptiedByLimits as exc:
            # No exercise left: the session goes, and the notes say why.
            for item in exc.changed:
                counts.setdefault(item["id"], {"dropped": 0, "changed": 0})
                counts[item["id"]]["emptied"] = counts[item["id"]].get("emptied", 0) + 1
            cut[str(family)] = cut.get(str(family), 0) + int(s.get("minutes") or 0)
            continue
        except (ValueError, KeyError, TypeError):
            out.append(s)
            continue
        if not done.get("limits"):
            out.append(s)
            continue
        for item in done["limits"]:
            counted = counts.setdefault(item["id"], {"dropped": 0, "changed": 0})
            key = "cued" if item.get("cue") else "changed"
            counted[key] = counted.get(key, 0) + 1
        out.append(
            {
                **s,
                "description": done["text"],
                "limited": [i["id"] for i in done["limits"]],
                "agreed": done.get("agreed"),
            }
        )
    return out, counts, cut


def season_notes(rows: list[dict[str, Any]], counts: dict[str, dict[str, int]]) -> list[dict]:
    """The revision's lines about what the limits did to the season (the plan's language)."""
    texts = {r["id"]: r["text"] for r in rows}
    out = []
    for ident, n in counts.items():
        parts = []
        if n.get("cued"):
            parts.append(f"de tekst staat als aandachtspunt bij {n['cued']} training(en)")
        if n.get("changed"):
            parts.append(f"{n['changed']} kracht-, mobiliteits- of coretraining(en) aangepast")
        if n.get("dropped"):
            parts.append(f"{n['dropped']} sessie(s) weggelaten")
        if n.get("emptied"):
            parts.append(
                f"{n['emptied']} sessie(s) vervallen: de beperking laat er geen oefening van over"
            )
        quoted = texts.get(ident, "")
        out.append(
            {
                "kind": "limit",
                "limit": ident,
                "text": f"Beperking “{quoted[:160]}”: {', '.join(parts)}.",
            }
        )
    return out


def _days_off(engine: Engine, first: date, last: date) -> set[date]:
    """The days of events the athlete does not train on (a holiday)."""
    from vibesynergy.query import races, season_method

    kb = season_method.load(engine)
    off: set[date] = set()
    for event in races.event_rows(engine, first, last, first):
        if not season_method.trains_on(kb, event.get("event_kind") or ""):
            end = date.fromisoformat(event["extra"]["end"])  # the day after its last day
            off |= {event["date"] + timedelta(days=n) for n in range((end - event["date"]).days)}
    return off


def _taken_out(
    engine: Engine, plan_id: str, today: date, rebuilt_from: date | None, data_dir: Any
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """The sessions (by id) a limit took out from tomorrow on, before ``rebuilt_from``, that
    may come back, and per session the changes of the revision that took it out. Only one that
    is still as that revision left it, with no limit, holiday or missing equipment in the way.
    When in doubt none: not after any other change of the plan (an undone one too), and not in
    a week that the build for a limit, or newly chosen training days, lay out on other days."""
    from vibesynergy.query import (
        equipment_plan,
        plan_builder,
        plan_revision,
        standing_agreements,
        workout_method,
    )
    from vibesynergy.query.planning import monday_of
    from vibesynergy.store.schema import plan_session

    def place(state: dict[str, Any] | None) -> tuple[date, str | None] | None:
        if state is None or state["status"] != "planned":
            return None
        kind = plan_builder._row_family(state["sport"], state.get("slot"))  # pyright: ignore[reportPrivateUsage]
        return date.fromisoformat(str(state["date"])), kind

    table, change = plan_revision.plan_revision, athlete_limit_change.c
    with engine.connect() as conn:
        revisions = conn.execute(
            select(table).where(table.c.plan_id == plan_id).order_by(table.c.id)
        ).all()
        asked = set(
            conn.execute(
                select(change.revision).where(change.action.not_in(("end", "undo")))
            ).scalars()
        )
        later = (plan_session.c.plan_id == plan_id, plan_session.c.date > today)
        found = conn.execute(select(plan_session).where(*later)).mappings()
        rows = {r["id"]: dict(r) for r in found}
    stands = plan_builder.standing(engine, plan_id)  # the end of a limit can be undone too
    limits_now = active_rows(engine)
    taken = {place(r) for r in rows.values()}
    back: dict[str, dict[str, Any]] = {}
    by: dict[str, dict[str, Any]] = {}
    was: set[Any] = set()  # where the sessions were that the limits changed
    anew: set[date] = set()
    for r in revisions:
        cause = r.cause or {}
        if set(cause.get("kinds") or [cause.get("kind")]) != {"limit"}:
            back, was, anew = {}, set(), set()
            continue
        if r.status != plan_revision.APPLIED:
            continue
        items = r.changes.get("sessions") or []
        was |= {place(i["before"]) for i in items}
        anew |= {monday_of(at[0]) for i in items if (at := place(i["after"])) and at not in was}
        # Not what the AI coach took out with a reason of its own.
        wrote = {r.version, *(t["version"] for t in r.tuning or [] if not t.get("own"))}
        for item in items if r.id in asked else []:
            row, at = rows.get(item["id"]), place(item["before"])
            if (
                row is not None
                and at is not None
                and row["status"] != "planned"
                and stands(row["version"], "session", row["id"]) in wrote
                and (row["date"], at[1]) not in taken
                and at[1] not in paused_sports(limits_now, row["date"])
                and (rebuilt_from is None or row["date"] < rebuilt_from)
            ):
                back[row["id"]], by[row["id"]] = row, r.changes
    if not back:
        return {}, {}
    days = [row["date"] for row in back.values()]
    chosen = plan_builder.chosen_settings(data_dir).get("training_days") or range(7)
    anew |= {monday_of(day) for day in days if day.weekday() not in chosen}
    off = _days_off(engine, min(days), max(days))
    method = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)
    return {
        ident: row
        for ident, row in back.items()
        if monday_of(row["date"]) not in anew
        and row["date"] not in off
        and not equipment_plan.lacks(method, row)
    }, by


def _hours_back(
    engine: Engine, plan_id: str, back: dict[str, dict[str, Any]], by: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The hours and target times of the weeks the sessions come ``back`` in: what now stands
    and those sessions, where the limit's revision (``by``) took them off; never above what it
    was before, and never what the athlete set."""
    from vibesynergy.query import plan_builder, plan_week_hours, template_season
    from vibesynergy.query.plan import family
    from vibesynergy.query.planning import monday_of
    from vibesynergy.store.schema import plan_target, plan_week

    agreed = plan_builder.agreed_on(engine, plan_id, asked=False)
    with engine.connect() as conn:
        found = conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id)).all()
        goals = conn.execute(select(plan_target).where(plan_target.c.plan_id == plan_id)).all()
    weeks = {w.monday: w for w in found}
    aims = {(g.week, g.sport): g for g in goals}
    hours: dict[date, dict[str, float]] = {}
    times: dict[tuple[date, str], float] = {}
    for ident, row in back.items():
        monday, sport = monday_of(row["date"]), family(row["sport"]) or "strength"
        week = weeks.get(monday)
        if week is None or not plan_week_hours.counts(
            template_season.counted(row), (), "all", True
        ):
            continue
        iso, seconds = monday.isoformat(), float(row["duration_s"] or 0)
        for item in by[ident].get("weeks") or []:
            most = ((item["before"] or {}).get("hours") or {}).get(sport) or 0
            if item["monday"] == iso and not agreed(week.version, "week", iso):
                now = hours.setdefault(monday, dict(week.hours or {}))
                had = now.get(sport) or 0
                if had < most:
                    now[sport] = round(min(most, had + seconds / 3600), 2)
        aim = aims.get((week.n, sport))
        for item in by[ident].get("targets") or []:
            most = (item["before"] or {}).get("time_s") or 0
            if (item["monday"], item["sport"]) == (iso, sport) and not (
                aim and (aim.distance_m or aim.load or agreed(aim.version, "target", iso, sport))
            ):
                had = times.get((monday, sport), (aim.time_s if aim else 0) or 0)
                times[monday, sport] = max(had, min(most, had + seconds))
    return [{"monday": m, "hours": h} for m, h in hours.items()], [
        {"monday": m, "sport": s, "time_s": t} for (m, s), t in times.items()
    ]


def plan_sessions(
    engine: Engine,
    today: date,
    *,
    rebuilt_from: date | None = None,
    data_dir: Any = None,
    put_back: bool = False,
) -> dict[str, Any]:
    """The session changes the limits ask for now, from tomorrow (a revision never changes
    today or the past): the strength, mobility and core sessions a template built whose
    exercises a limit changes now, or changed before, built again; and the planned sessions
    of a paused sport taken out (before ``rebuilt_from`` when the season builder rebuilt
    from there, which leaves those out itself), and a session the limits leave no exercise
    of taken out too (``emptied``). Agreements (the athlete's yes) stay. ``put_back``: a
    limit ended or changed, so what it took out and nothing pauses now comes back
    (``_taken_out``), with its share of the hours and targets (``weeks``, ``targets``).
    Returns ``{"sessions", "weeks", "targets", "rebuilt", "taken_out", "emptied"}``."""
    from vibesynergy.query import plan_builder, plan_model, workout_rerender
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return {"sessions": [], "weeks": [], "targets": [], "rebuilt": 0, "taken_out": 0}
    tomorrow = today + timedelta(days=1)
    is_agreed = plan_builder.agreed_on(engine, plan_id, asked=False)
    back: dict[str, dict[str, Any]] = {}
    by: dict[str, dict[str, Any]] = {}
    if put_back:
        back, by = _taken_out(engine, plan_id, today, rebuilt_from, data_dir)
    found = workout_rerender.changes(
        engine, tomorrow, today, only_limits=True, data_dir=data_dir, also=set(back)
    )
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
    by_id = {r["id"]: r for r in rows} | back
    returns = dict(back)  # as they were, or built again for another limit
    limits_now = active_rows(engine)
    items: list[dict[str, Any]] = []
    out_ids: set[str] = set()
    for r in rows:
        if rebuilt_from is not None and r["date"] >= rebuilt_from:
            continue
        family = plan_builder._row_family(r["sport"], r.get("slot"))  # pyright: ignore[reportPrivateUsage]
        if family in paused_sports(limits_now, r["date"]) and not is_agreed(
            r["version"], "session", r["id"]
        ):
            items.append({"id": r["id"], "remove": True})
            out_ids.add(r["id"])
    rebuilt = emptied = 0
    for c in found["changes"]:
        row = by_id.get(c["session_id"])
        if row is None or row["id"] in out_ids:
            continue
        if back.pop(row["id"], None) is not None:
            if c.get("remove"):
                del returns[row["id"]]
                continue  # another limit leaves nothing of it: it stays out
        elif is_agreed(row["version"], "session", row["id"]):
            continue
        if c.get("remove"):  # the limits leave none of its exercises
            items.append({"id": c["session_id"], "remove": True})
            out_ids.add(c["session_id"])
            emptied += 1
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
    items += [{"id": ident, "put_back": True, "by_limit": True} for ident in back]
    weeks, targets = _hours_back(engine, plan_id, returns, by) if returns else ([], [])
    return {
        "sessions": items,
        "weeks": weeks,
        "targets": targets,
        "rebuilt": rebuilt,
        "taken_out": len(out_ids),
        "emptied": emptied,
    }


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


# --- what a limit would leave of the plan ------------------------------------------------------

TOO_MUCH = 0.5  # a limit that would pause more than this share of the coming sessions warns


def conflicts(
    engine: Engine | None, reading: dict[str, Any], tr: Translator = ENGLISH
) -> list[str]:
    """Warnings when a limit would leave too little of the plan (#332): a workout of the
    method it leaves no exercise of (that session is dropped, never written empty), and
    sport pauses (confirmed or suggested) that cover more than half of the planned sessions
    of the next four weeks. Advice for the athlete and the AI coach; nothing is refused."""
    from vibesynergy.query import plan_builder, plan_model, workout_library, workout_method
    from vibesynergy.store.schema import plan_session

    if engine is None:
        return []
    out: list[str] = []
    rules = [{"id": "new", "text": "", "exercises": reading.get("exercises") or []}]
    if any(r["action"] != ALLOW for r in rules[0]["exercises"]):
        try:
            method = workout_method.load(engine)
        except Exception:  # no method: nothing to check against
            method = None
        emptied = []
        for template in workout_library.TEMPLATES:
            if method is None or template.garmin is None or not method.has(template.id):
                continue
            exercises = method.values(template.id).get("exercises") or []
            kept, changed = filter_exercises(exercises, rules)
            if exercises and changed and not kept:
                emptied.append(template.id)
        if emptied:
            out.append(
                tr(
                    "This limit leaves no exercise of {what}: those sessions are dropped, "
                    "not left empty.",
                    what=", ".join(emptied),
                )
            )
    paused = set(reading.get("sports") or []) | set(reading.get("suggested_sports") or [])
    plan_id = plan_model.current_plan_id(engine) if paused else None
    if plan_id is not None:
        start = utc_now().date()
        with engine.connect() as conn:
            rows = conn.execute(
                select(plan_session.c.sport, plan_session.c.slot).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date > start,
                    plan_session.c.date <= start + timedelta(days=28),
                )
            ).all()
        families = [plan_builder._row_family(r.sport, r.slot) for r in rows]  # pyright: ignore[reportPrivateUsage]
        hit = sum(1 for f in families if f in paused)
        if families and hit / len(families) > TOO_MUCH:
            out.append(
                tr(
                    "This limit would pause {n} of the {total} sessions planned in the next "
                    "four weeks: little of the plan is left. Talk it over with your AI coach.",
                    n=hit,
                    total=len(families),
                )
            )
    return out


# --- undo with the plan revision -----------------------------------------------------------------


def undo_revision(engine: Engine, revision: int, *, author: str, today: date) -> list[str]:
    """Undo of a plan revision a limit change caused (``plan_revision.revert``) also takes
    the limit back to how it was before, with a history row (``undo``), so a later rebuild
    does not apply it again: a change gets its old text and reading back, an end makes it
    active again, a new limit ends ("undone"). Nothing is deleted. Returns the limit ids."""
    with engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(athlete_limit_change)
                .where(athlete_limit_change.c.revision == int(revision))
                .order_by(athlete_limit_change.c.id.desc())
            ).mappings()
        ]
    done: list[str] = []
    why = f"undone with plan revision {revision}"
    now = utc_now()
    with engine.begin() as conn:
        for c in rows:
            if c["action"] == "undo":
                continue
            row = _row(conn, c["limit_id"])
            if c["action"] in ("add", "from_memory"):
                values: dict[str, Any] = {"status": ENDED, "ended_on": today, "end_reason": why}
            elif c["action"] == "end":
                values = {"status": ACTIVE, "ended_on": None, "end_reason": None}
            else:
                old_reading = c["old_reading"] or {}
                values = {
                    "text": c["old_text"] or row["text"],
                    "reading": old_reading,
                    "read_by": PARSER
                    if old_reading == parse(c["old_text"] or row["text"], row["started_on"])
                    else AI,
                }
            conn.execute(
                update(athlete_limit)
                .where(athlete_limit.c.id == c["limit_id"])
                .values(**values, updated_at=now)
            )
            after = {**row, **values}
            _history(
                conn,
                c["limit_id"],
                {
                    "action": "undo",
                    "old_text": row["text"],
                    "new_text": after["text"],
                    "old_reading": row["reading"],
                    "new_reading": after["reading"],
                    "author": _author(author),
                    "at": now,
                    "revision": int(revision),
                    "reason": why,
                },
            )
            done.append(c["limit_id"])
    return done


# --- as plan tools: proposals the athlete approves -----------------------------------------------

# The MCP tools that change a limit. A limit changes the plan, so it follows the plan's
# rules (``plan_proposals``): the athlete's own agent, the portal and the CLI write at
# once; an AI coach's change is a proposal under Waiting for you, the primary AI coach's
# with an approval reference at once. Never through the chat agreement (#319).
TOOLS = {
    "vibesynergy_limit_add": "add",
    "vibesynergy_limit_change": "change",
    "vibesynergy_limit_end": "end",
}


def describe(engine: Engine, tool: str, arguments: dict[str, Any], today: date) -> dict:
    """What a limit proposal would do, for Waiting for you; checked as far as it can be."""
    action = TOOLS[tool]
    if action == "add":
        reading = parse(_text(arguments.get("text")), today)
        if arguments.get("confirm_sports"):
            reading = confirmed(reading)
        return {
            "action": "limit_add",
            "text": arguments["text"],
            "understood": understood(reading),
            "warnings": conflicts(engine, reading),
        }
    with engine.connect() as conn:
        row = _row(conn, str(arguments.get("limit_id") or ""))
    if row["status"] != ACTIVE:
        raise ValueError("this limit has ended")
    if action == "end":
        return {"action": "limit_end", "limit_id": row["id"], "text": row["text"]}
    if arguments.get("reading") is not None:
        reading = check_reading(arguments["reading"])
    elif arguments.get("text"):
        reading = parse(_text(arguments["text"]), today)
    else:
        reading = row["reading"] or {}
    if arguments.get("confirm_sports"):
        reading = confirmed(reading)
    return {
        "action": "limit_reading" if arguments.get("reading") is not None else "limit_change",
        "limit_id": row["id"],
        "text": arguments.get("text") or row["text"],
        "understood": understood(reading),
        "warnings": conflicts(engine, reading),
    }


def execute(
    rt: Any, tool: str, arguments: dict[str, Any], *, author: str, today: date, reason: str
) -> dict[str, Any]:
    """Carry out one limit tool call (an approved proposal, or a write that may go at once)
    and let the plan follow. Returns the saved limit with ``plan`` and ``warnings``."""
    engine = rt.engine if hasattr(rt, "engine") else rt
    action = TOOLS[tool]
    a = arguments
    if action == "add":
        saved = add(
            engine,
            a.get("text") or "",
            author=author,
            today=today,
            injury_id=a.get("injury_id"),
            reason=reason,
            confirm_sports=bool(a.get("confirm_sports")),
        )
    elif action == "change":
        saved = change(
            engine,
            str(a.get("limit_id") or ""),
            author=author,
            today=today,
            text=a.get("text"),
            reading=a.get("reading"),
            reason=reason,
            confirm_sports=bool(a.get("confirm_sports")),
        )
    else:
        saved = end(
            engine, str(a.get("limit_id") or ""), author=author, today=today, reason=a.get("reason")
        )
    followed = follow(rt, saved, author=author, today=today) if hasattr(rt, "engine") else None
    revision = (followed or {}).get("revision")
    return {
        **saved["limit"],
        "plan": followed,
        "warnings": saved.get("warnings") or [],
        "version": revision,
    }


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
    already retired, or was moved before.

    Safe to repeat: the limit is written first and the memory item retired after. When the
    second step did not happen (a crash, a memory changed in between), calling it again
    finishes the move with the limit already there instead of refusing or adding twice."""
    from vibesynergy.query import coach

    origin = f"memory:{item_id}"
    for _attempt in range(3):
        current = coach.state(engine, "context")
        active = current.get("active") or {}
        items = [dict(r) for r in (active.get("payload") or {}).get("constraints") or []]
        found = next((r for r in items if r.get("id") == item_id), None)
        if found is None:
            raise ValueError(f"no coach-memory item {item_id!r}; see vibesynergy_coach_state")
        with engine.connect() as conn:
            moved = conn.execute(
                select(athlete_limit.c.id).where(athlete_limit.c.origin == origin)
            ).first()
        if not found.get("active", True):
            if moved is not None:
                raise ValueError(f"coach-memory item {item_id!r} is limit {moved.id} already")
            raise ValueError(f"coach-memory item {item_id!r} is retired already")
        plan = {
            "item": {k: found.get(k) for k in ("id", "kind", "text", "source")},
            "reading": parse(_text(found["text"]), today),
            "applied": False,
        }
        if not apply:
            return plan
        if moved is None:
            saved = add(
                engine,
                found["text"],
                author=author,
                today=today,
                origin=origin,
                reason=f"moved from coach memory item {item_id}",
            )
        else:  # written before, the memory item still active: finish the move
            saved = {
                "limit": get(engine, moved.id, today),
                "change_id": None,
                "how": None,
                "reshapes": False,
                "completed": True,
            }
        for row in items:
            if row.get("id") == item_id:
                row["active"] = False
        try:
            coach.apply_active(
                engine,
                "context",
                {"constraints": items},
                expected_version=current["version"],
                reason=f"moved to Limits as {saved['limit']['id']}",
                actor=author,
            )
        except coach.Conflict:
            continue  # the memory changed in between: read it again; the limit stays one
        return {**plan, **saved, "applied": True}
    raise ValueError(
        f"coach-memory item {item_id!r} kept changing; the limit is written, call again to "
        "retire the memory item"
    )
