"""The sport of a calendar item and of a race (#424 sport addendum): one vocabulary.

Only a workout, a group training, a training you give and a race have a sport
(``SPORT_KINDS``); the other kinds (a camp, a challenge, not available, a note) have none.
The first six are the chips of the item sheet; the rest is under "More…". A race is an
endurance or multisport race: no strength or yoga race. A multisport race has a ``format``
(``FORMATS``) and its legs (``LEG_SPORTS``); the standard distances of a format and the
distance chips of a sport are coaching content in the KB article ``race-formats``
(``race_formats``), these names are only the vocabulary.

``plan_type`` is the plan's sport (intervals.icu's type, ``sport_types``) for a workout of
the item; ``plan_family`` the older race sport the plan builder and the race blocks read
(``run``, ``ride``, ``swim``, ``trail``, ``triathlon``, ``duathlon`` or ``other``).
"""

from __future__ import annotations

from typing import Any

# The chips first, in the sheet's order; then the full list of "More…".
SPORTS: tuple[str, ...] = (
    "run",
    "trail",
    "ride",
    "swim",
    "strength",
    "multisport",
    "treadmill",
    "mtb",
    "gravel",
    "virtual_ride",
    "open_water",
    "walk",
    "hike",
    "yoga",
    "rowing",
    "nordic_ski",
    "other",
)
CHIPS = SPORTS[:6]
RACE_SPORTS: tuple[str, ...] = tuple(s for s in SPORTS if s not in ("strength", "yoga"))
SPORT_KINDS = ("race", "workout", "group_training", "coaching_session")
FORMATS = ("triathlon", "duathlon", "aquathlon", "swimrun", "other")
LEG_SPORTS = ("swim", "ride", "run", "rowing", "transition", "other")
WATERS = ("pool", "open_water")
# A race sport of before the addendum that is a multisport format now (migration 0102).
OLD_SPORTS = {"triathlon": "triathlon", "duathlon": "duathlon"}

_PLAN_TYPE = {
    "run": "Run",
    "trail": "TrailRun",
    "treadmill": "VirtualRun",
    "ride": "Ride",
    "virtual_ride": "VirtualRide",
    "mtb": "MountainBikeRide",
    "gravel": "GravelRide",
    "swim": "Swim",
    "open_water": "OpenWaterSwim",
    "strength": "WeightTraining",
    "walk": "Walk",
    "hike": "Hike",
    "yoga": "Yoga",
    "rowing": "Rowing",
    "nordic_ski": "NordicSki",
}
_FAMILY = {
    "run": "run",
    "treadmill": "run",
    "trail": "trail",
    "ride": "ride",
    "virtual_ride": "ride",
    "mtb": "ride",
    "gravel": "ride",
    "swim": "swim",
    "open_water": "swim",
}


def has_sport(kind: str | None) -> bool:
    """Whether an item of ``kind`` has a sport (and so may carry a workout)."""
    return (kind or "race") in SPORT_KINDS


# The plan's sport (intervals.icu's type) back to the item sport.
_ITEM_SPORT = {
    "Run": "run",
    "TrailRun": "trail",
    "VirtualRun": "treadmill",
    "Ride": "ride",
    "VirtualRide": "virtual_ride",
    "MountainBikeRide": "mtb",
    "GravelRide": "gravel",
    "Swim": "swim",
    "OpenWaterSwim": "open_water",
    "WeightTraining": "strength",
    "Walk": "walk",
    "Hike": "hike",
    "Yoga": "yoga",
    "Rowing": "rowing",
    "NordicSki": "nordic_ski",
}


def plan_type(sport: str | None, water: str | None = None) -> str:
    """The plan's sport (intervals.icu's type) of a workout or race of ``sport``. A swim in
    open water is ``OpenWaterSwim``; multisport and anything else ``Other``."""
    if sport == "swim" and water == "open_water":
        return "OpenWaterSwim"
    return _PLAN_TYPE.get(sport or "", "Other")


def of_plan(plan_sport: str | None) -> str:
    """The item sport of a planned session's sport ("Run" is ``run``)."""
    from vibesynergy.query.plan import family

    if plan_sport in _ITEM_SPORT:
        return _ITEM_SPORT[plan_sport]
    found = family(plan_sport)
    return found if found in SPORTS else "other"


def plan_family(row: dict[str, Any]) -> str | None:
    """The race sport as the plan builder and the race blocks read it: a multisport race is
    its format when that is a triathlon or a duathlon, else ``other``."""
    sport = row.get("sport")
    if sport is None:
        return None
    if sport == "multisport":
        fmt = row.get("format")
        return fmt if fmt in ("triathlon", "duathlon") else "other"
    if sport in OLD_SPORTS:
        return sport
    return _FAMILY.get(sport, "other")
