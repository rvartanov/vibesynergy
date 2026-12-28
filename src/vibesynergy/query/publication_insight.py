"""The coach's public insight line for an activity's VibeSynergy block.

The AI coach (the runner, or an AI app over MCP) writes an ``activity_assessment`` entry with
``vibesynergy_coach_write``. Only a sentence the coach marked as public is ever published:

- ``public_insight`` with ``activity_id`` on the entry (``meta.public_insight`` and
  ``meta.activity_id``, the group id). An empty ``public_insight`` withdraws the line.
- The earlier convention: ``details`` starting with ``public_insight`` and every activity in
  ``evidence_refs`` being this activity; the entry's summary (first line) is the insight.

Per activity the newest such entry (by ``at``) wins. The summary, caveat, details and other
coach, diary or health text are never published, and a line that names a lab test
(#219) or a health detail (``public_health``, #922) is refused. The line is one paragraph of at most
``MAX_CHARS`` characters without block markers; anything else is left out, not shortened.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select

from vibesynergy import ai_view
from vibesynergy.derive.unify import ACTIVITY_PRIORITY
from vibesynergy.query import public_health, views
from vibesynergy.query.coach_retract import not_retracted
from vibesynergy.store.schema import activity_unified, coach_decision_log, publication_ledger

ENTRY_TYPE = "activity_assessment"
MAX_CHARS = 300
MARKER = re.compile(r"^\s*public_insight\b")
# Brackets and comment tokens could look like the block's own markers.
_FORBIDDEN = re.compile(r"[\[\]]|/\*|\*/|<\*|\*>")
# The names of the listed lab tests (#219), Dutch and English.
_LAB_TESTS = (
    r"ferritin\w*|ijzer(tekort|gehalte|waarde|status)\w*|iron (level|deficiency|status)\w*|"
    r"ha?emoglobin\w*|ha?ematocri\w*|hb|leu[kc]ocyt\w*|vitamin\w*|folate|foliumzuur|"
    r"gluco\w*|hba1c|cholesterol\w*|hdl|ldl|triglyceri\w*|[ck]reatin\w*|egfr|sodium|natrium|"
    r"potassium|kalium|magnesium|alat|alt|crp|tsh|testostero\w*"
)
LAB_TEST = re.compile(
    rf"\b({_LAB_TESTS}|white blood cells?|witte bloedcel\w*|b-?12|vit\.? d|"
    r"ijzervoorra\w*|bloedsuiker\w*|blood sugar|"
    # Bare iron only with its value: "Iron Trail 50K" is a race.
    r"(?:ijzer|iron)\W+(?:(?:is|was|van|of)\W+)?\d+(?:[.,]\d+)?(?!\s*k))\b",
    re.IGNORECASE,
)
# Words that mean private health, diary or injury content in a public line (INS-2).
PRIVATE = re.compile(
    r"\b(hrv|readiness|slaap|sleep|rusthartslag|resting heart|rustpols|gewicht|weight|"
    r"bloeddruk|blood pressure|blessure|injur\w*|pijn|pain(?!\s+cave)|ziek\w*|sick\w*|ill(ness)?|"
    r"dagboek|diary|check-?in|"
    # Lab results (#219): the listed tests and the words around them, Dutch and English.
    r"lab|labs|lab\w*(uitslag|waarde|result|onderzoek|test)\w*|laborator\w*|bloed\w*|blood\w*|"
    rf"{_LAB_TESTS})\b",
    re.IGNORECASE,
)
# A public line is about the session; it never carries a link.
_LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
# Entries written this long before the activity day cannot be about it.
_EARLIEST = timedelta(days=1)


class InsightError(ValueError):
    """The public insight was not saved."""


def _listed(line: str, engine: Any = None) -> set[str]:
    """The words of ``PRIVATE`` in a line; with ``engine`` also whether it names a lab test of
    the athlete's own (#219)."""
    hits = {m.group(0).casefold() for m in PRIVATE.finditer(public_health.plain(line))}
    if engine is not None:
        from vibesynergy.query import lab_results

        if lab_results.named_in(engine, line):
            hits.add("lab test")
    return hits


def names_lab_test(text: str, engine: Any) -> bool:
    """Whether a text names a lab test, a listed one or one of the athlete's own (#219)."""
    from vibesynergy.query import lab_results

    seen = public_health.flat(text)
    return bool(LAB_TEST.search(seen)) or lab_results.named_in(engine, seen)


# Words about a lab report as a whole, for a file or picture that may be one.
_LAB_REPORT = re.compile(
    r"\b(labs?|lab\w*(uitslag|waarde|result|onderzoek|test|report|rapport)\w*|laborator\w*|"
    r"bloed(uitslag|waarde|onderzoek|test|beeld|prik|afname|resulta)\w*|"
    r"blood\W?(results?|values?|tests?|work|panel|counts?|draw))\b",
    re.IGNORECASE,
)


# Listed tests that are also everyday words in sport: what is in a drink, gel or pill, the
# altitude column of a file. Only a value or a verdict beside one makes it a lab result.
_EVERYDAY = (
    r"(?:vitamin\w*|vit\.?)(?:\W{1,2}[a-ek]\W?\d{0,2}\b)?|b-?12|foliumzuur|folate|"
    r"gluco\w*|bloedsuiker\w*|blood sugar|sodium|natrium|potassium|kalium|magnesium|"
    r"[ck]reatin\w*|alt|hb"
)
_EVERYDAY_WORD = re.compile(rf"\b(?:{_EVERYDAY})(?!\w)", re.IGNORECASE)
_VERDICT = r"(?:laag|lage|lager|hoog|hoge|hoger|low|lower|high|higher|tekort|deficien\w*)"
# A unit of a laboratory, as a report writes it beside the test or in the next column. Grams or
# milligrams per litre are left out: a sports drink is labelled that way.
_MICRO = "\u00b5\u03bcu"
_LAB_UNIT = (
    rf"(?:(?:[mnp{_MICRO}]mol|[mk{_MICRO}]?i?u|[mk]?ie|[np{_MICRO}]g|mcg|meq)\s*/\s*(?:d?l|ml)"
    r"|m?g\s*/\s*dl|mmol/mol)"
)
_EVERYDAY_RESULT = re.compile(
    rf"\b(?:{_EVERYDAY})(?!\w)\W{{0,3}}"
    r"(?:(?:is|was|van|of|op|at|bij|te|too|iets|wat|slightly|erg|very|nu|now)\W+){0,3}"
    # A dose, a height or a number of times is no value of a test.
    rf"(?:{_VERDICT}\b|\d++(?:[.,]\d++)?+(?!\s*(?:[-\u2013]\s*\d+\s*)?"
    r"(?:mg|g|gr|gram\w*|mcg|[\u00b5\u03bcu]g|ie|iu|ml|m|km|x|%|keer|times)(?![\w/])))"
    # "Glucose (mmol/L),5.4": the unit stands between the test and its value.
    rf"|\b(?:{_EVERYDAY})(?!\w)\W{{0,4}}{_LAB_UNIT}\W{{0,4}}[<>]?\s*\d"
    rf"|\b(?:{_VERDICT}|tekort aan|lack of)\W+(?:{_EVERYDAY})(?!\w)",
    re.IGNORECASE,
)


def about_labs(text: str, engine: Any) -> bool:
    """Whether a text is about lab results, where nobody read them for certain (#1014): it names
    a lab report, a test that is only that, or an everyday word such as sodium with its value.
    ``names_lab_test`` is the wider check for when they were read."""
    seen = public_health.flat(text)
    if _LAB_REPORT.search(seen) or _EVERYDAY_RESULT.search(seen):
        return True
    return names_lab_test(_EVERYDAY_WORD.sub(" ", seen), engine)


def private_words(line: str, engine: Any = None) -> set[str]:
    """Every private word in a public line: the listed ones and health details in any form."""
    return _listed(line, engine) | public_health.found(line)


def name_words(name: str, engine: Any = None) -> set[str]:
    """``private_words`` for the name of a planned session, where a body part is ordinary."""
    return _listed(public_health.name_words(name), engine) | public_health.found_in_name(name)


def private(line: str, engine: Any = None) -> bool:
    """Whether a public line has a private word in it (INS-2)."""
    return bool(private_words(line, engine))


def normalise(text: str | None, engine: Any = None) -> str | None:
    """One line, single spaces; None when empty or not publishable. A stored line is held to
    the listed words here; ``_held`` weighs the wider health check for it."""
    if not isinstance(text, str):
        return None
    line = " ".join(text.split())
    if not line or len(line) > MAX_CHARS or _FORBIDDEN.search(line):
        return None
    if _listed(line, engine) or _LINK.search(line):
        return None
    return line


def validate(text: str, engine: Any = None) -> str:
    """The stored form of a public insight; '' withdraws it."""
    if not isinstance(text, str):
        raise InsightError("public_insight must be text")
    if not text.strip():
        return ""
    line = " ".join(text.split())
    if len(line) > MAX_CHARS:
        raise InsightError(f"public_insight must be at most {MAX_CHARS} characters")
    if _FORBIDDEN.search(line):
        raise InsightError("public_insight must not contain [, ], /* or */")
    if private(line, engine):
        raise InsightError(
            f"public_insight {public_health.REFUSED} Rewrite it about the session only, or "
            "leave the insight out."
        )
    if _LINK.search(line):
        raise InsightError("public_insight must not contain a link")
    return line


def validate_name(text: str, engine: Any = None) -> str:
    """The stored form of the workout name the AI coach writes with its insight (#188): one
    line, at most ``workout_texts.MAX_NAME`` characters, nothing private, no link."""
    from vibesynergy.query import workout_texts

    if not isinstance(text, str):
        raise InsightError("workout_name must be text")
    line = " ".join(text.split())
    if len(line) > workout_texts.MAX_NAME:
        raise InsightError(f"workout_name must be at most {workout_texts.MAX_NAME} characters")
    if private(line, engine):
        raise InsightError(f"workout_name {public_health.REFUSED} Name the session only.")
    if _LINK.search(line):
        raise InsightError("workout_name must not contain a link")
    return line


def _resolves_to(engine, ref: Any, group: str) -> bool | None:
    """True/False for an activity ref of this/another activity; None for other refs."""
    if not isinstance(ref, str) or ":" not in ref:
        return None
    try:
        return views.resolve_activity(engine, ref) == group
    except ValueError:
        return None


def public_by_details(entry_type: str, details: Any) -> bool:
    """Whether an entry's first line is public by the earlier convention."""
    return entry_type == ENTRY_TYPE and isinstance(details, str) and bool(MARKER.match(details))


def marked_for(engine: Any, details: str | None, refs: list | None) -> list[str]:
    """The workouts whose public line an entry of the earlier convention is: ``details``
    starts with ``public_insight`` and ``refs`` name them. ValueError for a workout that is
    not there: its line cannot be checked yet."""
    out = []
    for ref in refs or [] if isinstance(details, str) and MARKER.match(details) else []:
        if isinstance(ref, str) and ":" in ref:
            try:
                # The full engine, as publication reads it: an AI's view can hide the workout.
                out.append(views.resolve_activity(ai_view.full_engine(engine), ref))
            except (LookupError, ValueError):
                if ref.split(":", 1)[0] in ACTIVITY_PRIORITY:
                    raise ValueError(
                        "public_insight in details names an activity that is not there: write "
                        "it with activity_id once the activity is"
                    ) from None
    return out


def _from_entry(engine, row, group: str) -> tuple[bool, str | None]:
    """(about this activity, insight or None) for one coach entry."""
    meta = row["meta"] if isinstance(row["meta"], dict) else {}
    if "public_insight" in meta and meta.get("activity_id"):
        # The group id can change after writing: a Strava-only activity becomes the
        # Garmin group once Garmin's copy arrives (1 Nov). Resolve the stored id again.
        if meta["activity_id"] != group and not _resolves_to(engine, meta["activity_id"], group):
            return False, None
        return True, normalise(meta.get("public_insight"), engine)
    details = meta.get("details")
    if isinstance(details, str) and MARKER.match(details):
        refs = meta.get("evidence_refs") or []
        found = [_resolves_to(engine, ref, group) for ref in refs]
        activities = [hit for hit in found if hit is not None]
        if activities and all(activities):
            summary = (row["text"] or "").split("\n", 1)[0]
            return True, normalise(summary, engine)
    return False, None


def _group_day(engine, group: str) -> date | None:
    with engine.connect() as conn:
        return conn.scalar(
            select(activity_unified.c.local_date).where(activity_unified.c.group_id == group)
        )


def _entries(engine, group: str, subject_id: int):
    """The coach entries that may be about ``group``, newest first."""
    day = _group_day(engine, group)
    if day is None:
        return []
    with engine.connect() as conn:
        rows = (
            conn.execute(
                select(
                    coach_decision_log.c.id,
                    coach_decision_log.c.at,
                    coach_decision_log.c.text,
                    coach_decision_log.c.meta,
                )
                .where(
                    coach_decision_log.c.subject_id == subject_id,
                    coach_decision_log.c.entry_type == ENTRY_TYPE,
                    coach_decision_log.c.for_date >= day - _EARLIEST,
                    not_retracted(),
                )
                .order_by(desc(coach_decision_log.c.at), desc(coach_decision_log.c.id))
            )
            .mappings()
            .all()
        )
    return rows


def _version(row, text: str | None) -> dict[str, Any]:
    at = row["at"]
    return {
        "text": text,
        "entry_id": row["id"],
        "at": at.isoformat() if isinstance(at, datetime) else at,
    }


def standing(row: Any) -> str:
    """The text a ledger row (or None) says is on the platform: its section, or while a write
    is unfinished what was there before it."""
    if row is None:
        return ""
    row = getattr(row, "_mapping", row)
    return (row["owned_block"] if row["state"] == "verified" else row["base_description"]) or ""


def _held(engine, group: str, text: str) -> tuple[bool, bool]:
    """(left out, only where it already is) for a stored line. A line from before the wider
    health check (#922) that it would refuse is not published any more, but where it already
    stands on Strava or Garmin it stays: a stricter check never takes published text away."""
    if not public_health.found(text):
        return False, False
    # The real copies, also for an AI's view that hides Strava's: only whether it is there.
    refs = ai_view.copies(engine, [group]).get(group) or []
    with ai_view.full_engine(engine).connect() as conn:
        rows = [
            row
            for ref in refs
            for row in conn.execute(
                select(publication_ledger).where(
                    publication_ledger.c.source == str(ref).partition(":")[0],
                    publication_ledger.c.source_id == str(ref).partition(":")[2],
                )
            )
        ]
    there = any(text in standing(row) for row in rows)
    return not there, there


def for_activity(engine, activity_id: str, *, subject_id: int = 1) -> dict[str, Any] | None:
    """The current public insight: ``{"text", "entry_id", "at"}`` or None. ``only_there``:
    the line stays where it is published and goes nowhere else; ``earlier`` are then the lines
    before it that may stand on the other places, newest first (``for_place``)."""
    group = views.resolve_activity(engine, activity_id)
    kept: list[dict[str, Any]] = []  # lines that only stay where they are, newest first
    for row in _entries(engine, group, subject_id):
        about, text = _from_entry(engine, row, group)
        if not about:
            continue
        if text is None:
            break
        left_out, only_there = _held(engine, group, text)
        if left_out:
            continue  # an earlier line stands: the check never takes that one away
        if not only_there:
            kept.append(_version(row, text))
            break
        kept.append(_version(row, text) | {"only_there": True})
    if not kept:
        return None
    return kept[0] | ({"earlier": kept[1:]} if kept[1:] else {})


def for_place(insight: dict[str, Any] | None, there: str) -> dict[str, Any] | None:
    """The insight for one place, where ``there`` stands now (``standing``)."""
    for line in [insight, *insight.get("earlier", [])] if insight else []:
        if not line.get("only_there") or line["text"] in there:
            return line
    return None


def versions(
    engine, activity_id: str, *, subject_id: int = 1, limit: int = 10
) -> list[dict[str, Any]]:
    """Every public insight the AI coach wrote for the activity, newest first (#114): its
    history. Each entry in the coach log is one version (source: the AI coach); a withdrawn
    or unpublishable line has ``text`` None. The first is the current one."""
    group = views.resolve_activity(engine, activity_id)
    out = []
    for row in _entries(engine, group, subject_id):
        about, text = _from_entry(engine, row, group)
        if about:
            if text is not None and _held(engine, group, text)[0]:
                text = None
            out.append(_version(row, text))
            if len(out) >= limit:
                break
    return out


def written_since(engine, since: datetime, *, subject_id: int = 1) -> set[str]:
    """The activities (group ids now) with a public insight entry written since ``since``."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(coach_decision_log.c.meta).where(
                coach_decision_log.c.subject_id == subject_id,
                coach_decision_log.c.entry_type == ENTRY_TYPE,
                coach_decision_log.c.at >= since,
                not_retracted(),
            )
        ).scalars()
        ids = {
            str(meta["activity_id"])
            for meta in rows
            if isinstance(meta, dict) and "public_insight" in meta and meta.get("activity_id")
        }
    out = set()
    for activity_id in ids:
        try:
            out.add(views.resolve_activity(engine, activity_id))
        except (LookupError, ValueError):
            continue
    return out


def recent(rt, *, days: int = 2, today: date | None = None) -> dict[str, Any]:
    """Activities of the last ``days`` days with a Strava copy, and whether each has an
    insight, so the evening routine knows what to fill. Newest first."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import publication_format

    if not 1 <= days <= 14:
        raise ValueError("days runs from 1 to 14")
    today = today or today_in(rt.settings.timezone)
    with rt.engine.connect() as conn:
        rows = (
            conn.execute(
                select(
                    activity_unified.c.group_id,
                    activity_unified.c.local_date,
                    activity_unified.c.sport,
                    activity_unified.c.name,
                    activity_unified.c.sources,
                )
                .where(activity_unified.c.local_date > today - timedelta(days=days))
                .order_by(desc(activity_unified.c.start_utc))
            )
            .mappings()
            .all()
        )
        ledger = {
            (row.source, row.source_id): row.state
            for row in conn.execute(
                select(
                    publication_ledger.c.source,
                    publication_ledger.c.source_id,
                    publication_ledger.c.state,
                )
            )
        }
    out = []
    copies = ai_view.copies(rt.engine, [row["group_id"] for row in rows])
    for row in rows:
        refs = [str(ref) for ref in copies.get(row["group_id"]) or []]
        strava = publication_format.copies(ai_view.full(rt), row["group_id"], refs, "strava")
        if len(strava) != 1:
            continue
        found = for_activity(rt.engine, row["group_id"])
        out.append(
            {
                "id": row["group_id"],
                "local_date": row["local_date"].isoformat(),
                "sport": row["sport"],
                "name": row["name"],
                "strava": ledger.get(("strava", strava[0])) or "not_published",
                "insight": "present" if found else "missing",
                "insight_entry_id": found["entry_id"] if found else None,
            }
        )
    return {
        "activities": out,
        "missing": [item["id"] for item in out if item["insight"] == "missing"],
    }


def resolve_link(engine, activity_id: str) -> str:
    """The group id a new entry links to; a clear error for an unknown activity."""
    try:
        return views.resolve_activity(engine, activity_id)
    except ValueError as exc:
        raise InsightError(str(exc)) from exc
