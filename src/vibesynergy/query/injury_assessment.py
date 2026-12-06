"""One open complaint, assessed on its own and per sport (#328).

Before #328 the latest pain score of any complaint at or above the refuse threshold made the
whole day rest, for every sport. This module looks at the pattern of the latest pain entry
(``journal.PATTERN_FIELDS``) and decides, per complaint:

- ``whole_day``: high pain that is continuous, frequent, lasts hours, is there at rest,
  during or after exercise, at night, gets worse, radiates or feels electric, or whose
  pattern is not fully known. The whole day rests, as before #328. An old entry (one score
  and a timing) is always this: its pattern is unknown.
- ``scoped``: high pain that is explicitly short (seconds or minutes), intermittent and comes
  with specific movements, while the score at rest is known and lower and the athlete said
  there is no pain at night. Only the sports that
  load the region rest (and the exercises the knowledge base names); the rest of the day is
  kept free of hard work, and the advice recommends having it assessed. Which sports load a
  region and up to which score this applies come from the knowledge base
  (``injury_method``); without that rule the complaint stays ``whole_day`` and the missing
  rule is named.
- ``warning``: pain above the warning threshold but under the high one, or a complaint that
  is getting worse: no hard work (as before #328).

Part two (#328):

- night pain that is only **positional** (when lying on the area, easing when changing
  position) no longer rests the whole day by itself; night pain that wakes you whatever the
  position, is constant, or whose kind is unknown still does;
- a **professional's assessment** with the verdict ``train`` or ``avoid`` clears radiating or
  electric pain and night pain for the narrow case (``cleared``); the verdict ``rest`` keeps
  the whole day. Red flags (illness, red-flag notes, pain that changes how you move, a
  complaint getting worse) and continuous, frequent, long or resting pain are never cleared;
- an open **retrospective period** that is the newest information stands for today with its
  highest score and an unknown pattern (so: strict);
- the scoped outcome carries what the knowledge base adds: region-sparing sessions per sport
  (``spare``), exercise codes to leave out (``leave_out``) and rehab work (``rehab``).

Missing data is never read as no symptoms: a NULL field is unknown, and unknown keeps the
strict outcome. This is no diagnosis; the texts point to a physiotherapist or doctor.
"""

from __future__ import annotations

from typing import Any

# Why high pain rests the whole day, in the order the advice names them.
WHY_ORDER = (
    "rest_high",
    "exercise_high",
    "after_high",
    "night",
    "continuous",
    "frequent",
    "long",
    "worse",
    "nerve",
    "not_movement",
    "assessed_rest",
    "unknown",
)
# The words for each reason, keys of the i18n catalogue: "Pain 8/10 at rest, so rest today".
WHY_TEXT = {
    "rest_high": "at rest",
    "exercise_high": "during exercise",
    "after_high": "after exercise",
    "night": "at night",
    "continuous": "that is continuous",
    "frequent": "that comes often",
    "long": "that lasts hours or does not go away",
    "worse": "that is getting worse",
    "nerve": "that radiates or feels electric",
    "not_movement": "that is not only with some movements",
    "assessed_rest": "with a professional's advice to rest",
    "unknown": "whose pattern is not fully known",
}
# What a professional's verdict ``train`` or ``avoid`` may clear for the narrow case.
CLEARABLE = frozenset({"nerve", "night"})
CLEARING_VERDICTS = frozenset({"train", "avoid"})
# Sport families (``plan.family``) as words; keys of the i18n catalogue.
SPORT_NAMES = {
    "run": "runs",
    "ride": "rides",
    "swim": "swims",
    "walk": "walks",
    "strength": "strength sessions",
    "core": "core sessions",
    "mobility": "mobility sessions",
}
# Characters that may point to a nerve: never scoped.
NERVE_CHARACTERS = frozenset({"radiating", "electric"})
SHORT_DURATIONS = frozenset({"seconds", "minutes"})


def structured(entry: dict[str, Any] | None) -> bool:
    """Whether a pain entry says anything about its pattern (an entry since #328)."""
    from vibesynergy.query.journal import PATTERN_FIELDS

    return bool(entry) and any(entry.get(name) is not None for name in PATTERN_FIELDS)


def strict_reasons(
    entry: dict[str, Any], high: int, cleared: frozenset[str] = frozenset()
) -> list[str]:
    """Why high pain in ``entry`` must rest the whole day; empty when it is short,
    intermittent and movement-specific. Unknown fields count against a narrower outcome.
    ``cleared``: reasons a professional's assessment cleared (a part of ``CLEARABLE``)."""
    cleared = cleared & CLEARABLE
    why: set[str] = set()
    invalid = False

    def score(name: str) -> int | None:
        nonlocal invalid
        value = entry.get(name)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10:
            invalid = True  # a value that is not a score: never narrower
            return None
        return value

    rest, movement = score("pain_rest"), score("pain_movement")
    exercise, after = score("pain_exercise"), score("pain_after")
    if rest is not None and rest >= high:
        why.add("rest_high")
    if exercise is not None and exercise >= high:
        why.add("exercise_high")
    if after is not None and after >= high:
        why.add("after_high")
    night = entry.get("pain_night")
    # Anything but an explicit "no" counts as pain at night, unless it is explicitly
    # positional (#328: only when lying on it, easing when changing position).
    if (
        night is not None
        and night is not False
        and entry.get("pain_night_kind") != "positional"
        and "night" not in cleared
    ):
        why.add("night")
    frequency, duration = entry.get("frequency"), entry.get("duration")
    if frequency == "continuous":
        why.add("continuous")
    elif frequency == "frequent":
        why.add("frequent")
    if duration in ("hours", "persistent"):
        why.add("long")
    if entry.get("course") == "worse":
        why.add("worse")
    character = entry.get("character") or []
    if isinstance(character, str):
        character = [character]
    if {str(c).strip().lower() for c in character} & NERVE_CHARACTERS and "nerve" not in cleared:
        why.add("nerve")
    if movement is not None and movement < high and not why:
        why.add("not_movement")  # the high score is not the movement's: where is it from?
    # Each part of "short, intermittent, movement-specific, quiet at rest, not at night" must
    # be known: an unknown one keeps the whole-day rest.
    if (
        invalid
        or frequency is None
        or duration is None
        or rest is None
        or movement is None
        or night is None
    ):
        why.add("unknown")
    elif not why and (frequency != "intermittent" or duration not in SHORT_DURATIONS):
        why.add("unknown")  # a value outside the known ones: never narrower
    if entry.get("affects_movement"):
        why.add("unknown")  # a hard rule of its own; never narrowed here
    return [w for w in WHY_ORDER if w in why]


def assess(item: dict[str, Any], *, high: int, flag: int) -> dict[str, Any] | None:
    """The outcome for one open complaint (``journal`` injury with ``latest`` and
    ``injury_method``), or None when its latest pain says nothing for today's rules."""
    flags = item.get("flags") or []
    names = {f.get("rule") for f in flags}
    pain = item.get("latest_pain")
    entry = item.get("latest") or {}
    base = {
        "injury_id": item.get("id"),
        "title": item.get("title"),
        "body_part": item.get("body_part"),
        "pain": pain,
    }
    span = item.get("span_now")
    if isinstance(span, dict) and isinstance(span.get("pain_high"), int):
        # An open retrospective period is the newest information: its highest score stands
        # for today, its pattern unknown (#328). Never 0 for what was not said.
        pain, entry = span["pain_high"], {}
        base = {**base, "pain": pain, "span": _span_view(span)}
    assessment = item.get("assessment") if isinstance(item.get("assessment"), dict) else None
    verdict = (assessment or {}).get("verdict")
    cleared = CLEARABLE if verdict in CLEARING_VERDICTS else frozenset()
    if assessment:
        base = {**base, "assessment": dict(assessment)}
    worse = "worsening" in names or entry.get("course") == "worse"
    if pain is not None and pain >= high:
        if not structured(entry):
            # An old entry, or a new one with only a score: its meaning is unchanged.
            return {**base, "outcome": "whole_day", "why": [], "pattern_known": False}
        why = strict_reasons(entry, high, cleared)
        if worse and "worse" not in why:
            why.append("worse")
        if verdict == "rest":
            why.append("assessed_rest")
        if why:
            why = [w for w in WHY_ORDER if w in why]
            return {**base, "outcome": "whole_day", "why": why, "pattern_known": True}
        # What the assessment cleared that would otherwise have rested the whole day.
        used = sorted(set(strict_reasons(entry, high)) - set(strict_reasons(entry, high, cleared)))
        method = item.get("injury_method") or {}
        region = method.get("region")
        limit = method.get("max_pain")
        missing = []
        if limit is None:
            missing.append("[scoped] max_pain")
        if not isinstance(region, dict) or not _sport_list(region.get("sports")):
            region = None
            missing.append(f"[regions.{item.get('body_part')}]")
        if missing or region is None or limit is None:
            return {
                **base,
                "outcome": "whole_day",
                "why": [],
                "pattern_known": True,
                "missing_rule": f"injury-method {', '.join(missing)}",
            }
        if pain > limit:
            return {
                **base,
                "outcome": "whole_day",
                "why": [],
                "pattern_known": True,
                "above_scoped_max": limit,
            }
        out = {
            **base,
            "outcome": "scoped",
            "sports": _sport_list(region["sports"]),
            "exercises": list(region.get("exercises") or []),
            "provoking": [str(p) for p in entry.get("provoking") or []],
            "resume": method.get("resume") or None,
            "assessment_advised": True,
            "kb_version": method.get("version"),
        }
        # Part two (#328): what the knowledge base adds, and what made it scoped.
        for key in ("spare", "leave_out", "rehab"):
            if region.get(key):
                out[key] = region[key]
        if used:
            out["cleared"] = used
        if entry.get("pain_night") is True and entry.get("pain_night_kind") == "positional":
            out["night_positional"] = True
        if entry.get("functional"):
            out["functional"] = [str(f) for f in entry["functional"]]
        cues = {lang: text for lang in ("en", "nl") if (text := cue(out, lang))}
        if cues:
            out["cue"] = cues
        return out
    if (pain is not None and pain >= flag) or "pain_above_3" in names or worse:
        return {**base, "outcome": "warning", "worse": worse}
    return None


def cue(found: dict[str, Any], lang: str) -> str | None:
    """The line an adjusted workout carries for a scoped complaint, in the style of Limits
    (#332): the instruction only ("Adjusted for a complaint: swims only as kick sets with a
    board; without push-ups."), never the complaint's title, notes or body part."""
    from vibesynergy.i18n import Translator
    from vibesynergy.query.limits import exercise_label

    if found.get("outcome") != "scoped":
        return None
    tr = Translator(lang)
    parts = []
    for sport in found.get("sports") or []:
        spare = (found.get("spare") or {}).get(sport) or {}
        name = spare.get(lang) or spare.get("en")
        if name:
            parts.append(tr("{sports} only as {what}", sports=tr(SPORT_NAMES[sport]), what=name))
    codes = found.get("leave_out") or []
    if codes:
        labels = [tr(exercise_label(c)) for c in codes]
        parts.append(tr("without {what}", what=", ".join(labels)))
    if not parts:
        return None
    return tr("Adjusted for a complaint: {what}.", what="; ".join(parts))


def _span_view(span: dict[str, Any]) -> dict[str, Any]:
    """The period's facts the advice names: since when (and how exact), the range."""
    return {
        k: span[k]
        for k in ("start", "start_precision", "pain_low", "pain_high")
        if span.get(k) is not None
    }


def _sport_list(value: Any) -> list[str]:
    """Sports from a region table: a non-empty list of strings, else nothing."""
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str) and v]
