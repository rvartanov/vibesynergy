"""A custom distance in the plan builder (#802): the kilometres the athlete enters decide the
build-up.

A custom distance gets the build-up of the nearest standard distance of the sport by the
entered kilometres (the bands are data of the KB article ``race-formats``, ``[plan_bands]``;
a triathlon by its bike leg). The long sessions of each sport scale with the kilometres
against the band's standard (``scale`` of the band; the method's limits stay the cap). Beyond
the largest band the builder says plainly that the goal is outside what the method supports.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from vibesynergy.query.race_formats import LEGS

# The builder's custom field of each leg (``plan_builder.validate``).
FIELDS = {"swim": "swim_km", "ride": "bike_km", "run": "run_km"}


@dataclass(frozen=True)
class Band:
    """What a custom distance maps to: the standard distance ``distance``, the athlete's
    ``km`` per leg, the standard's ``ref`` per leg and the ``scale`` of each leg's long
    sessions (entered against standard, within the band data's limits)."""

    distance: str
    km: dict[str, float]
    ref: dict[str, float]
    scale: dict[str, float]


def resolve(formats: dict[str, Any], sport: str, custom: Any) -> Band:
    """The band of a custom distance. Raises ``plan_builder.InputError`` (nl and en text) when
    the deciding leg is missing or the distance is beyond the largest band; a KB without
    bands for the sport refuses as well."""
    from vibesynergy.query.plan_builder import InputError

    table = (formats.get("plan_bands") or {}).get(sport)
    if table is None:
        raise InputError(
            "A custom distance needs the distance bands of the knowledge base (race-formats, "
            "plan_bands for {sport}); choose a standard distance.",
            sport=sport,
        )
    custom = custom if isinstance(custom, dict) else {}
    km = {leg: float(custom[FIELDS[leg]]) for leg in LEGS if custom.get(FIELDS[leg])}
    deciding = table["by"]
    if deciding not in km:
        raise InputError(
            "Enter the distance in kilometres ({field}) for a custom distance.",
            field=f"custom.{FIELDS[deciding]}",
        )
    asked = km[deciding]
    band = next((b for b in table["bands"] if asked <= b["upto_km"]), None)
    if band is None:
        last = table["bands"][-1]
        raise InputError(
            "{km} km is beyond the longest {sport} distance the method supports "
            "({limit} km). Choose a shorter distance.",
            km=_fmt(asked),
            sport=sport,
            limit=_fmt(last["upto_km"]),
        )
    low, high = table["scale"]
    scale = {
        leg: min(high, max(low, km[leg] / band["ref_km"][leg]))
        for leg in km
        if leg in band["ref_km"]
    }
    return Band(band["distance"], km, band["ref_km"], scale)


def read(
    formats: dict[str, Any], settings: dict[str, Any], *, strict: bool = True
) -> tuple[dict[str, Any], Band | None]:
    """The one place that reads builder settings through the band of a custom distance (#830):
    the builder, replan and the plan checks all call it. Returns the settings with
    ``distance`` set to the band's standard distance, and the band; settings of a standard
    distance come back as they are, with no band. ``strict=False`` (a check of a stored plan)
    keeps the settings as they are when the band cannot be read; strict raises as ``resolve``."""
    if settings.get("distance") != "custom":
        return settings, None
    try:
        band = resolve(formats, str(settings.get("sport")), settings.get("custom"))
    except ValueError:
        if strict:
            raise
        return settings, None
    return {**settings, "distance": band.distance}, band


def shown(engine: Any, settings: dict[str, Any]) -> dict[str, Any]:
    """``settings`` as the method offer and the plan's rules judge them: a custom distance
    as its band, else unchanged (lenient, as ``read``: nothing is refused here)."""
    if settings.get("distance") != "custom":
        return settings
    from vibesynergy.query import race_formats

    return read(race_formats.load(engine), settings, strict=False)[0]


def _fmt(value: float) -> str:
    return f"{value:g}"
