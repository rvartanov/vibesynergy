"""One sport vocabulary for the plan (#232): intervals.icu's activity types.

A plan session's ``sport`` is copied to intervals.icu as the event's type, and intervals.icu
refuses a type it does not know (``running``, ``ride``, ``strength``): the session then had
no copy there and, while Garmin delivery hung on that copy, never reached the watch. Every
write of a plan session therefore goes through ``normalise``: a known spelling becomes the
type (``running`` → ``Run``, ``cycling`` → ``Ride``, ``strength`` → ``WeightTraining``,
``mobility`` → ``Yoga``), case and spaces, hyphens and underscores aside; anything else is
refused with the allowed list.
"""

from __future__ import annotations

from vibesynergy.query import sport_family

# intervals.icu's types that a planned session uses.
TYPES: tuple[str, ...] = (
    "Run",
    "TrailRun",
    "VirtualRun",
    "Ride",
    "VirtualRide",
    "MountainBikeRide",
    "GravelRide",
    "Swim",
    "OpenWaterSwim",
    "WeightTraining",
    "Workout",
    "Walk",
    "Hike",
    "Yoga",
    "Rowing",
    "NordicSki",
    "Other",
)

# Other spellings, written without case, spaces, hyphens or underscores.
ALIASES: dict[str, str] = {
    "running": "Run",
    "jog": "Run",
    "jogging": "Run",
    "hardlopen": "Run",
    "trail": "TrailRun",
    "trailrunning": "TrailRun",
    "treadmill": "VirtualRun",
    "treadmillrunning": "VirtualRun",
    "ride": "Ride",
    "cycling": "Ride",
    "bike": "Ride",
    "biking": "Ride",
    "roadcycling": "Ride",
    "roadbike": "Ride",
    "fietsen": "Ride",
    "virtualcycling": "VirtualRide",
    "indoorcycling": "VirtualRide",
    "indoorride": "VirtualRide",
    "zwift": "VirtualRide",
    "mtb": "MountainBikeRide",
    "mountainbike": "MountainBikeRide",
    "mountainbiking": "MountainBikeRide",
    "gravel": "GravelRide",
    "gravelcycling": "GravelRide",
    "swimming": "Swim",
    "zwemmen": "Swim",
    "poolswim": "Swim",
    "lapswimming": "Swim",
    "openwater": "OpenWaterSwim",
    "openwaterswimming": "OpenWaterSwim",
    "strength": "WeightTraining",
    "strengthtraining": "WeightTraining",
    "weight": "WeightTraining",
    "weights": "WeightTraining",
    "kracht": "WeightTraining",
    "krachttraining": "WeightTraining",
    "walking": "Walk",
    "wandelen": "Walk",
    "hiking": "Hike",
    "rowing": "Rowing",
    "row": "Rowing",
    "roeien": "Rowing",
    "crosscountryskiing": "NordicSki",
    # Mobility (#126): intervals.icu has no mobility type; Yoga is the one that fits.
    "mobility": "Yoga",
    "mobiliteit": "Yoga",
    "stretching": "Yoga",
    "rekken": "Yoga",
}


def _key(value: str) -> str:
    return "".join(ch for ch in value.casefold() if ch not in " -_")


_LOOKUP: dict[str, str] = {**{_key(t): t for t in TYPES}, **ALIASES}


def known(value: str | None) -> str | None:
    """The type for ``value``, or None when it is not a known spelling. A provider's own
    key (``road_biking``, ``lap_swimming``) that is no listed spelling takes the type of its
    sport family (``sport_family``), so the three views agree."""
    if value is None:
        return None
    found = _LOOKUP.get(_key(value))
    if found is None and value.strip():
        found = sport_family.TYPE_OF_FAMILY.get(sport_family.classify(value) or "")
    return found


def normalise(value: str | None) -> str | None:
    """intervals.icu's type for a session's sport. None or empty stays None; an unknown value
    is a ``ValueError`` that lists the allowed types."""
    if value is None or not value.strip():
        return None
    found = known(value)
    if found is None:
        raise ValueError(
            f"unknown sport {value!r}: use one of {', '.join(TYPES)} "
            "(running, cycling, strength and mobility are understood too)"
        )
    return found


def lenient(value: str | None) -> str | None:
    """For copies of what another service already holds (an import): the type when known,
    else the value as it is."""
    if value is None or not value.strip():
        return value
    return known(value) or value
