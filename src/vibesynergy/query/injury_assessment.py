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

Missing data is never read as no symptoms: a NULL field is unknown, and unknown keeps the
strict outcome. This is no diagnosis; the texts point to a physiotherapist or doctor.
"""

from __future__ import annotations

from typing import Any

# The pain scale's register: the one place that says what a latest pain score means (#684).
# Two readers use it with a deliberate difference. The diary's warning on the complaint
# (``journal.injury_flags``, rule ``pain_above_3``) starts ABOVE ``JOURNAL_WARNING_ABOVE``, so
# at 4/10. The day's assessment for the advice (``assess`` below, the safety floor) is more
# sensitive: from ``DAY_FLAG_FROM`` (3/10) hard work stays off, and from ``DAY_HIGH_FROM``
# (7/10) the day rests or, for a short movement-specific pattern, the loading sports rest. So
# 3/10 has no diary warning but does keep today's work easy. Help text, tests and the coach
# prompt read these numbers, not their own.
JOURNAL_WARNING_ABOVE = 3
DAY_FLAG_FROM = 3
DAY_HIGH_FROM = 7


def pain_meaning(score: int | None) -> dict[str, Any]:
    """What one latest pain score means on each screen. ``None`` (unknown) means nothing:
    never "no pain". ``day`` is ``ok`` (nothing for the day), ``flag`` (no hard work today) or
    ``high`` (the day or the loading sports rest, by the pattern, see ``assess``)."""
    if score is None:
        return {"score": None, "diary_warning": False, "day": "ok"}
    day = "high" if score >= DAY_HIGH_FROM else "flag" if score >= DAY_FLAG_FROM else "ok"
    return {"score": score, "diary_warning": score > JOURNAL_WARNING_ABOVE, "day": day}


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
    "unknown": "whose pattern is not fully known",
}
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


def strict_reasons(entry: dict[str, Any], high: int) -> list[str]:
    """Why high pain in ``entry`` must rest the whole day; empty when it is short,
    intermittent and movement-specific. Unknown fields count against a narrower outcome."""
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
    if night is not None and night is not False:
        why.add("night")  # anything but an explicit "no" counts as pain at night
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
    if {str(c).strip().lower() for c in character} & NERVE_CHARACTERS:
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
    worse = "worsening" in names or entry.get("course") == "worse"
    if pain is not None and pain >= high:
        if not structured(entry):
            # An old entry, or a new one with only a score: its meaning is unchanged.
            return {**base, "outcome": "whole_day", "why": [], "pattern_known": False}
        why = strict_reasons(entry, high)
        if worse and "worse" not in why:
            why.append("worse")
        if why:
            return {**base, "outcome": "whole_day", "why": why, "pattern_known": True}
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
        return {
            **base,
            "outcome": "scoped",
            "sports": _sport_list(region["sports"]),
            "exercises": list(region.get("exercises") or []),
            "provoking": [str(p) for p in entry.get("provoking") or []],
            "resume": method.get("resume") or None,
            "assessment": True,
            "kb_version": method.get("version"),
        }
    if (pain is not None and pain >= flag) or "pain_above_3" in names or worse:
        return {**base, "outcome": "warning", "worse": worse}
    return None


def _sport_list(value: Any) -> list[str]:
    """Sports from a region table: a non-empty list of strings, else nothing."""
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str) and v]
