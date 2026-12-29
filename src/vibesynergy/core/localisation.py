"""Localisation (#436): one region choice that sets every display format and unit.

A region (Netherlands, United States, United Kingdom, Germany/Europe) fills all parts:
the date order, 12- or 24-hour time, the first day of the week, the decimal separator,
distance (with pace and speed), elevation, temperature, wind, weight and height. Each part
can then be set on its own ("custom"). Storage stays metric, ISO and UTC; these parts only
change what is shown and entered.

The choice is a portal preference (``localisation`` in ``portal-prefs.json``), so it applies
at once on every device: ``{"region": "us", "custom": {"temperature": "c"}}``. Without one,
the older ``[user]`` config keys still count: ``units = "imperial"`` means the United States,
and a ``temperature`` or ``wind`` that differs from the region's default is a custom part.

``core/user_datetime.py``, ``core/weather_units.py`` and the formatters below read the parts
of the active install (:func:`activate`); the portal's twin is ``static/js/format.js``.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

REGIONS = ("nl", "us", "uk", "de")
DEFAULT_REGION = "nl"
PREF_KEY = "localisation"
PREFS_FILE = "portal-prefs.json"  # portal/prefs.py FILE; read here so core needs no portal import

# Every part with its allowed values.
PARTS: dict[str, tuple[str, ...]] = {
    "date_order": ("dmy", "mdy"),
    "clock": ("24", "12"),
    "week_start": ("mon", "sun"),
    "decimal": ("comma", "point"),
    "distance": ("km", "mi"),
    "elevation": ("m", "ft"),
    "temperature": ("c", "f"),
    "wind": ("kmh", "ms", "kn", "bft", "mph"),
    "weight": ("kg", "lb"),
    "height": ("cm", "in"),
}

M_PER_MILE = 1609.344
M_PER_FOOT = 0.3048
KG_PER_LB = 0.45359237
CM_PER_INCH = 2.54


@dataclass(frozen=True)
class Localisation:
    region: str = DEFAULT_REGION
    date_order: str = "dmy"
    clock: str = "24"
    week_start: str = "mon"
    decimal: str = "comma"
    distance: str = "km"
    elevation: str = "m"
    temperature: str = "c"
    wind: str = "kmh"
    weight: str = "kg"
    height: str = "cm"

    def parts(self) -> dict[str, str]:
        return {k: v for k, v in asdict(self).items() if k != "region"}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# The parts each region fills. The UK keeps kg/cm (metric body measures are the norm there)
# and the Celsius scale, with miles on the road.
REGION_DEFAULTS: dict[str, Localisation] = {
    "nl": Localisation(region="nl"),
    "de": Localisation(region="de"),
    "uk": Localisation(region="uk", decimal="point", distance="mi", wind="mph"),
    "us": Localisation(
        region="us",
        date_order="mdy",
        clock="12",
        week_start="sun",
        decimal="point",
        distance="mi",
        elevation="ft",
        temperature="f",
        wind="mph",
        weight="lb",
        height="in",
    ),
}


def region_defaults(region: str) -> Localisation:
    return REGION_DEFAULTS.get(region, REGION_DEFAULTS[DEFAULT_REGION])


def validate(value: Any) -> dict[str, Any]:
    """The stored preference: a known region and only known custom parts and values."""
    if not isinstance(value, dict):
        raise ValueError("localisation: an object with region and custom")
    region = value.get("region", DEFAULT_REGION)
    if region not in REGIONS:
        raise ValueError(f"localisation: region must be one of {REGIONS}")
    custom = value.get("custom") or {}
    if not isinstance(custom, dict):
        raise ValueError("localisation: custom must be an object")
    clean: dict[str, str] = {}
    for part, choice in custom.items():
        if part not in PARTS or choice not in PARTS[part]:
            raise ValueError(f"localisation: unknown part or value {part}={choice!r}")
        if getattr(region_defaults(region), part) != choice:
            clean[part] = choice
    return {"region": region, "custom": clean}


def legacy(units: str = "metric", temperature: str = "c", wind: str = "kmh") -> dict[str, Any]:
    """The preference the older ``[user]`` keys stand for, when none is stored yet."""
    region = "us" if units == "imperial" else DEFAULT_REGION
    base = region_defaults(region)
    custom = {}
    if temperature in PARTS["temperature"] and temperature != base.temperature:
        custom["temperature"] = temperature
    if wind in PARTS["wind"] and wind != base.wind:
        custom["wind"] = wind
    return {"region": region, "custom": custom}


def resolve(stored: Any = None, *, units="metric", temperature="c", wind="kmh") -> Localisation:
    """All parts: the region's defaults with the custom parts over them."""
    try:
        chosen = validate(stored) if stored is not None else legacy(units, temperature, wind)
    except ValueError:
        chosen = legacy(units, temperature, wind)
    return replace(region_defaults(chosen["region"]), **chosen["custom"])


def for_settings(settings: Any) -> Localisation:
    """The install's localisation: the stored preference, else the ``[user]`` config keys."""
    return _resolve_settings(settings, _stored(Path(settings.data_dir)))


def _resolve_settings(settings: Any, stored: Any) -> Localisation:
    return resolve(
        stored,
        units=getattr(settings, "units", "metric"),
        temperature=getattr(settings, "temperature", "c"),
        wind=getattr(settings, "wind", "kmh"),
    )


def for_portal(settings: Any) -> dict[str, Any]:
    """All parts for the portal, and whether a region was ever chosen: until then the
    decimal separator follows the language, as before #436."""
    return {
        **for_settings(settings).to_dict(),
        "chosen": _stored(Path(settings.data_dir)) is not None,
    }


def _stored(data_dir: Path) -> Any:
    try:
        prefs = json.loads((data_dir / PREFS_FILE).read_text())
    except (OSError, ValueError):
        return None
    return prefs.get(PREF_KEY) if isinstance(prefs, dict) else None


# The install whose parts the formatters use when no explicit one is passed. One install
# serves one athlete; the portal, the worker and the MCP server each activate it on start.
_active: Any = None
_cache: tuple[float, Localisation | None] | None = None


def activate(settings: Any) -> None:
    global _active, _cache
    _active, _cache = settings, None


def active_data_dir() -> Path | None:
    """The active install's data folder, or None before one is activated."""
    return Path(_active.data_dir) if _active is not None else None


def active_timezone() -> str | None:
    """The active install's time zone name, or None before one is activated."""
    return getattr(_active, "timezone", None) if _active is not None else None


def active() -> Localisation:
    """The active install's parts (re-read when the preference file changes); NL without one."""
    return configured() or REGION_DEFAULTS[DEFAULT_REGION]


def configured() -> Localisation | None:
    """Explicit or legacy unit choices; None preserves older server text formatting."""
    global _cache
    if _active is None:
        return None
    try:
        stamp = (Path(_active.data_dir) / PREFS_FILE).stat().st_mtime
    except OSError:
        stamp = 0.0
    if _cache is None or _cache[0] != stamp:
        stored = _stored(Path(_active.data_dir))
        loc = _resolve_settings(_active, stored)
        _cache = (stamp, loc if stored is not None or loc != region_defaults("nl") else None)
    return _cache[1]


def _loc(loc: Localisation | None) -> Localisation:
    return loc if loc is not None else active()


# Numbers and units ------------------------------------------------------------------------


def number(value: float, digits: int = 0, loc: Localisation | None = None) -> str:
    """'1.234,5' (comma decimal) or '1,234.5' (point decimal)."""
    text = f"{value:,.{digits}f}"
    if _loc(loc).decimal == "comma":
        text = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return text


def distance_value(metres: float, loc: Localisation | None = None) -> float:
    """Distance in the selected unit, before display rounding."""
    return metres / (M_PER_MILE if _loc(loc).distance == "mi" else 1000)


def distance(metres: float, loc: Localisation | None = None, digits: int | None = None) -> str:
    """'12,30 km' or '7.64 mi'."""
    loc = _loc(loc)
    amount = distance_value(metres, loc)
    if digits is None:
        digits = 2 if amount < 100 else 1
    return f"{number(amount, digits, loc)} {loc.distance}"


def pace(metres_per_second: float, loc: Localisation | None = None) -> str:
    """Running pace: '5:12/km' or '8:22/mi'."""
    loc = _loc(loc)
    if metres_per_second <= 0:
        return "-"
    per = M_PER_MILE if loc.distance == "mi" else 1000
    total = round(per / metres_per_second)
    return f"{total // 60}:{total % 60:02d}/{loc.distance}"


def threshold_pace(seconds_per_km: float, loc: Localisation | None = None) -> str:
    """Stored running threshold as a pace; metric exports historically drop fractions."""
    loc = _loc(loc)
    seconds = (
        round(seconds_per_km * M_PER_MILE / 1000) if loc.distance == "mi" else int(seconds_per_km)
    )
    return f"{seconds // 60}:{seconds % 60:02d}/{loc.distance}"


def pace_offset(seconds_per_km: float) -> str:
    """Signed running pace adjustment, e.g. '+5 s/km' or '+8.0 s/mi'."""
    loc = configured()
    if loc is None:
        return f"{seconds_per_km:+g} s/km"
    seconds = seconds_per_km / distance_value(1000, loc)
    sign = "-" if seconds < 0 else "+"
    return f"{sign}{number(abs(seconds), 1, loc)} s/{loc.distance}"


def speed(metres_per_second: float, loc: Localisation | None = None) -> str:
    """'25,2 km/h' or '15.7 mph'."""
    loc = _loc(loc)
    if loc.distance == "mi":
        return f"{number(metres_per_second * 3600 / M_PER_MILE, 1, loc)} mph"
    return f"{number(metres_per_second * 3.6, 1, loc)} km/h"


def elevation(metres: float, loc: Localisation | None = None) -> str:
    """'120 m' or '394 ft'."""
    loc = _loc(loc)
    if loc.elevation == "ft":
        return f"{number(metres / M_PER_FOOT, 0, loc)} ft"
    return f"{number(metres, 0, loc)} m"


def weight(kg: float, loc: Localisation | None = None) -> str:
    """'72,4 kg' or '159.6 lb'."""
    loc = _loc(loc)
    if loc.weight == "lb":
        return f"{number(kg / KG_PER_LB, 1, loc)} lb"
    return f"{number(kg, 1, loc)} kg"


def limits(low: float, high: float, unit: str, loc: Localisation | None = None) -> dict[str, str]:
    """The lowest and highest value a field takes and their unit, as the athlete fills them in:
    low, high and unit as "20", "400", "kg" or "44.1", "881.8", "lb". ``unit`` is the
    stored one; rounded to the inside, so that both ends are accepted."""
    loc = _loc(loc)
    shown, per = {
        "kg": (loc.weight, KG_PER_LB),
        "cm": (loc.height, CM_PER_INCH),
        "km": (loc.distance, M_PER_MILE / 1000),
    }.get(unit, (unit, 1.0))
    if shown == unit:
        return {"low": f"{low:g}", "high": f"{high:g}", "unit": unit}
    ends = math.ceil(round(low / per * 10, 6)) / 10, math.floor(round(high / per * 10, 6)) / 10
    least, most = (number(end, 0 if end == int(end) else 1, loc) for end in ends)
    return {"low": least, "high": most, "unit": shown}


def pace_limits(
    low: float, high: float, unit: str, loc: Localisation | None = None
) -> dict[str, str]:
    """The same for a pace in seconds per ``unit`` (km or 100 m): "2:00", "15:00", "min/km"."""
    if unit == "km" and _loc(loc).distance == "mi":
        unit, low, high = "mi", low * M_PER_MILE / 1000, high * M_PER_MILE / 1000
    first, last = math.ceil(low), math.floor(high)
    return {
        "low": f"{first // 60}:{first % 60:02d}",
        "high": f"{last // 60}:{last % 60:02d}",
        "unit": f"min/{unit}",
    }


def height(cm: float, loc: Localisation | None = None) -> str:
    """'180 cm' or '71 in'."""
    loc = _loc(loc)
    if loc.height == "in":
        return f"{number(cm / CM_PER_INCH, 0, loc)} in"
    return f"{number(cm, 0, loc)} cm"
