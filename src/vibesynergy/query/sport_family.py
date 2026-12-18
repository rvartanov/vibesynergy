"""One sport-family mapping (#686 U03).

The plan, the activity presentation and the plan's sport types each used to keep their own
table of words. They disagreed on the edge cases (is ``trail_walking`` a run? is rowing a
family? is ``swimrun`` a swim or a run?), so the same activity was a run in one place and a
walk in another. This module is the one place that names the families and the order in which
the words are tried; the three views below only choose what they show:

- ``plan.family``: the families a planned session is matched on (``PLAN_FAMILIES``);
- ``units.family``: how a measurement is presented (pace, speed, time only);
- ``sport_types``: the intervals.icu type a family is written as (``TYPE_OF_FAMILY``).

Ordering rules, kept on purpose:

1. A multisport holder (``triathlon``, ``swimrun``, ``multi_sport`` …) has no single
   family: its parts count for their own sport.
2. Core and stability and Pilates come before mobility and strength, whose words a core or
   Pilates activity's name may also carry (#250, #673). Pilates is its own family; reports
   group it under core (``plan.report_family``).
3. Yoga and stretching are mobility (#126).
4. ``trail`` names a run only when no other family's word is in the name: ``trail_walking``
   is a walk, ``trail_cycling`` a ride, plain ``trail`` a run.

A sport that matches nothing has no family (``None``); nothing is guessed.
"""

from __future__ import annotations

from functools import lru_cache

# Tried in this order; the first family with a word in the name wins.
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("multisport", ("multi_sport", "multisport", "triathlon", "duathlon", "aquathlon", "swimrun")),
    ("run", ("run", "treadmill")),
    ("ride", ("cycl", "bik", "ride")),
    ("swim", ("swim",)),
    ("row", ("row",)),
    ("core", ("core", "kern", "stabili")),
    ("pilates", ("pilates",)),
    ("mobility", ("mobility", "mobiliteit", "yoga", "stretch")),
    ("strength", ("strength", "training", "fitness", "gym")),
    ("walk", ("walk", "hik")),
    ("conditioning", ("breath", "meditat", "cardio", "hiit", "elliptical")),
)
# Words that only name a family when no other family's word is in the name.
WEAK_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (("run", ("trail",)),)

# The families a planned session is matched on; the others have none in the plan.
PLAN_FAMILIES = frozenset(
    {"run", "ride", "swim", "core", "pilates", "mobility", "strength", "walk"}
)
# The families whose activity is shown by time only (no pace or speed).
TIME_FAMILIES = frozenset({"core", "pilates", "mobility", "strength", "conditioning"})
# The intervals.icu type a family is written as when the spelling itself is not a known type.
TYPE_OF_FAMILY: dict[str, str] = {
    "run": "Run",
    "ride": "Ride",
    "swim": "Swim",
    "row": "Rowing",
    "core": "WeightTraining",
    "pilates": "Yoga",
    "mobility": "Yoga",
    "strength": "WeightTraining",
    "walk": "Walk",
}


@lru_cache(maxsize=512)
def classify(sport: str | None) -> str | None:
    """The family of a sport key or name (any provider), or None when no word matches."""
    text = (sport or "").lower()
    found = next((name for name, words in RULES if any(w in text for w in words)), None)
    return found or next(
        (name for name, words in WEAK_RULES if any(w in text for w in words)), None
    )
